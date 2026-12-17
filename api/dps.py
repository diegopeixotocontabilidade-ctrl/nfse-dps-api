"""
Endpoint serverless (Vercel Python): POST /api/dps

Recebe JSON com os dados da DPS, monta o XML, valida no XSD 1.02, assina com o
certificado A1 configurado nas variáveis de ambiente e devolve o XML assinado.
Opcionalmente (campo "enviar": true) envia a DPS assinada para a SEFIN:
restrita por padrão; produção só se NFSE_AMBIENTE=producao.

Variáveis de ambiente (configuradas na Vercel, nunca no código):
  NFSE_API_TOKEN      token que o cliente envia em "Authorization: Bearer <token>"
  NFSE_CERT_PFX_B64   conteúdo do .pfx codificado em base64
  NFSE_CERT_SENHA     senha do .pfx
  NFSE_AMBIENTE       "restrita" (padrão) ou "producao"
"""
import base64
import json
import os
import hmac
import tempfile
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dps_nfse import (DPS, Endereco, Iss, Prestador, Servico, Tomador,  # noqa: E402
                      build_dps_xml, validar_xsd)
from assinatura import assinar_dps  # noqa: E402
from transmissao import AMBIENTES, enviar_dps  # noqa: E402

MAX_BODY = 64 * 1024


def _endereco(d):
    if not d:
        return None
    return Endereco(logradouro=d["logradouro"], numero=d["numero"], bairro=d["bairro"],
                    c_mun=d["c_mun"], cep=d["cep"], complemento=d.get("complemento"))


def dict_para_dps(d: dict) -> DPS:
    p = d["prestador"]
    t = d.get("tomador")
    s = d["servico"]
    i = d.get("iss", {})
    return DPS(
        c_mun_emissor=d["c_mun_emissor"],
        serie=str(d["serie"]),
        n_dps=str(d["n_dps"]),
        d_compet=date.fromisoformat(d["d_compet"]),
        prestador=Prestador(
            cnpj_ou_cpf=p["cnpj_ou_cpf"], razao_social=p["razao_social"],
            endereco=_endereco(p["endereco"]), op_simp_nac=str(p["op_simp_nac"]),
            reg_esp_trib=str(p.get("reg_esp_trib", "0")),
            reg_ap_trib_sn=p.get("reg_ap_trib_sn"), im=p.get("im"),
            fone=p.get("fone"), email=p.get("email")),
        tomador=Tomador(cnpj_ou_cpf=t["cnpj_ou_cpf"], razao_social=t["razao_social"],
                        endereco=_endereco(t.get("endereco")), fone=t.get("fone"),
                        email=t.get("email")) if t else None,
        servico=Servico(c_mun_prestacao=s["c_mun_prestacao"], c_trib_nac=s["c_trib_nac"],
                        x_desc=s["x_desc"], c_nbs=s.get("c_nbs")),
        v_serv=float(d["v_serv"]),
        iss=Iss(trib_iss=str(i.get("trib_iss", "1")), tp_ret_issqn=str(i.get("tp_ret_issqn", "1")),
                p_aliq=i.get("p_aliq")),
        tp_amb=str(d.get("tp_amb", "2")),
        ind_dest=str(d.get("ind_dest", "0")),
    )


def processar(d: dict, pfx_bytes: bytes, senha: str) -> dict:
    enviar = bool(d.get("enviar", False))
    ambiente = os.environ.get("NFSE_AMBIENTE", "restrita")
    if ambiente not in AMBIENTES:
        raise ValueError("NFSE_AMBIENTE inválido")
    dps = dict_para_dps(d)
    if enviar and str(dps.tp_amb) != AMBIENTES[ambiente][1]:
        raise ValueError(f"tp_amb deve ser {AMBIENTES[ambiente][1]} no ambiente {ambiente}")
    xml = build_dps_xml(dps)
    erros = validar_xsd(xml)
    if erros:
        return {"ok": False, "erros_xsd": erros}
    with tempfile.NamedTemporaryFile(suffix=".pfx", delete=True) as f:
        f.write(pfx_bytes)
        f.flush()
        assinado = assinar_dps(xml, f.name, senha=senha)
    erros_pos = validar_xsd(assinado)
    if erros_pos:
        return {"ok": False, "erros_xsd": erros_pos}
    saida = {"ok": True, "erros_xsd": [], "xml_assinado_b64": base64.b64encode(assinado).decode()}
    if enviar:
        envio = enviar_dps(assinado, pfx_bytes, senha, ambiente)
        saida["ambiente"] = ambiente
        saida["sefin_status"] = envio["status"]
        saida["sefin_resposta"] = envio["resposta"]
        saida["ok"] = envio["status"] in (200, 201)
    return saida


class handler(BaseHTTPRequestHandler):
    def _responder(self, status, corpo):
        data = json.dumps(corpo, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        token_esperado = os.environ.get("NFSE_API_TOKEN", "")
        auth = self.headers.get("Authorization", "")
        if not token_esperado or not hmac.compare_digest(auth, f"Bearer {token_esperado}"):
            return self._responder(401, {"erro": "não autorizado"})
        tam = int(self.headers.get("Content-Length", "0") or 0)
        if tam <= 0 or tam > MAX_BODY:
            return self._responder(413, {"erro": "corpo ausente ou grande demais"})
        try:
            d = json.loads(self.rfile.read(tam))
            pfx_b64 = os.environ.get("NFSE_CERT_PFX_B64", "")
            senha = os.environ.get("NFSE_CERT_SENHA", "")
            if not pfx_b64 or not senha:
                return self._responder(500, {"erro": "certificado não configurado no servidor"})
            resultado = processar(d, base64.b64decode(pfx_b64), senha)
            return self._responder(200 if resultado["ok"] else 422, resultado)
        except (ValueError, KeyError, TypeError) as e:
            return self._responder(400, {"erro": str(e)})
        except Exception:
            # não devolvemos detalhes internos (podem conter dados sensíveis)
            return self._responder(500, {"erro": "falha interna"})
