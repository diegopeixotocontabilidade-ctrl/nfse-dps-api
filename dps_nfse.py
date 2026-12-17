"""
Gerador de DPS (Declaração de Prestação de Serviço) para a NFS-e Nacional, leiaute 1.02.

Escopo desta versão:
- Monta o XML da DPS (prestador, tomador opcional, serviço, valores, ISSQN).
- Valida o XML contra os XSD oficiais (DPS_v1.02.xsd).
- NÃO assina (XMLDSig com certificado A1) e NÃO envia (gzip/base64/mTLS).
  Essas etapas ficam fora deste módulo e são indicadas no fim do arquivo.

Todos os campos seguem os nomes do leiaute (XML) para facilitar a conferência com o Anexo I.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from lxml import etree

NS = "http://www.sped.fazenda.gov.br/nfse"
_HERE = Path(__file__).resolve().parent
XSD_DIR = next(
    (c for c in (_HERE / "xsd" / "1.02", _HERE.parent / "xsd" / "1.02") if c.exists()),
    _HERE / "xsd" / "1.02",
)
VERSAO_LEIAUTE = "1.02"
VERSAO_APLIC = "nfse-gerador-0.1"
TZ_BRASILIA = timezone(timedelta(hours=-3))


# ---------------------------------------------------------------- utilitários

def so_digitos(s: str) -> str:
    return re.sub(r"\D", "", s or "")


def dv_cnpj_valido(cnpj: str) -> bool:
    d = so_digitos(cnpj)
    if len(d) != 14 or d == d[0] * 14:
        return False
    def dv(base: str, pesos: list[int]) -> str:
        soma = sum(int(n) * p for n, p in zip(base, pesos))
        r = soma % 11
        return "0" if r < 2 else str(11 - r)
    d1 = dv(d[:12], [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])
    d2 = dv(d[:12] + d1, [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])
    return d[12] == d1 and d[13] == d2


def dv_cpf_valido(cpf: str) -> bool:
    d = so_digitos(cpf)
    if len(d) != 11 or d == d[0] * 11:
        return False
    def dv(base: str) -> str:
        soma = sum(int(n) * p for n, p in zip(base, range(len(base) + 1, 1, -1)))
        r = (soma * 10) % 11
        return "0" if r == 10 else str(r)
    return d[9] == dv(d[:9]) and d[10] == dv(d[:10])


def fmt_dec(valor: float | str, casas: int = 2) -> str:
    """Formata decimal com ponto e casas fixas, como exigido pelo leiaute."""
    return f"{float(valor):.{casas}f}"


def id_dps(c_mun: str, inscricao: str, serie: str, n_dps: str) -> str:
    """
    Identificador da DPS (45 posições): 'DPS' + cMun(7) + tipoInsc(1) +
    inscFed(14, CPF com zeros à esquerda) + série(5) + nDPS(15).
    tipoInsc = '1' (CNPJ ou CPF numérico).
    """
    doc = so_digitos(inscricao)
    insc14 = doc.zfill(14)
    return f"DPS{c_mun}1{insc14}{serie.zfill(5)}{n_dps.zfill(15)}"


# ---------------------------------------------------------------- modelos

@dataclass
class Endereco:
    logradouro: str
    numero: str
    bairro: str
    c_mun: str            # código IBGE (7)
    cep: str              # 8 dígitos
    complemento: Optional[str] = None


@dataclass
class Prestador:
    cnpj_ou_cpf: str
    razao_social: str
    endereco: Endereco
    op_simp_nac: str                   # 1 não optante, 2 MEI, 3 ME/EPP
    reg_esp_trib: str = "0"            # 0..9 (ver TSRegEspTrib)
    reg_ap_trib_sn: Optional[str] = None   # obrigatório se op_simp_nac == 3
    im: Optional[str] = None
    fone: Optional[str] = None
    email: Optional[str] = None


@dataclass
class Tomador:
    cnpj_ou_cpf: str
    razao_social: str
    endereco: Optional[Endereco] = None
    fone: Optional[str] = None
    email: Optional[str] = None


@dataclass
class Servico:
    c_mun_prestacao: str       # cLocPrestacao (IBGE)
    c_trib_nac: str            # cTribNac (6 dígitos)
    x_desc: str                # xDescServ (até 2000)
    c_nbs: Optional[str] = None


@dataclass
class Iss:
    trib_iss: str = "1"        # 1 tributável, 2 imunidade, 3 exportação, 4 não incidência
    tp_ret_issqn: str = "1"    # 1 não retido, 2 retido pelo tomador, 3 retido pelo intermediário
    p_aliq: Optional[float] = None   # alíquota (%) — obrigatória em decisão judicial, opcional aqui


@dataclass
class DPS:
    # identificação
    c_mun_emissor: str                     # cLocEmi (IBGE)
    serie: str
    n_dps: str
    d_compet: date
    prestador: Prestador
    servico: Servico
    v_serv: float
    iss: Iss = field(default_factory=Iss)
    tomador: Optional[Tomador] = None
    tp_amb: str = "2"                      # 1 produção, 2 homologação (ver ressalva)
    dh_emi: Optional[datetime] = None      # padrão: agora, em UTC
    ind_dest: str = "0"                    # 0 destinatário = tomador; 1 destinatário diferente do tomador
    fin_nfse: str = "0"                    # 0 regular


# ---------------------------------------------------------------- montagem

def _el(pai, tag, texto=None, **attrs):
    el = etree.SubElement(pai, f"{{{NS}}}{tag}")
    if texto is not None:
        el.text = str(texto)
    for k, v in attrs.items():
        el.set(k, str(v))
    return el


def _endereco_nac(pai, e: Endereco):
    end = _el(pai, "end")
    en = _el(end, "endNac")
    _el(en, "cMun", e.c_mun)
    _el(en, "CEP", so_digitos(e.cep).zfill(8))
    _el(end, "xLgr", e.logradouro)
    _el(end, "nro", e.numero)
    if e.complemento:
        _el(end, "xCpl", e.complemento)
    _el(end, "xBairro", e.bairro)
    return end


def _doc(pai, doc: str):
    d = so_digitos(doc)
    if len(d) == 14:
        _el(pai, "CNPJ", d)
    elif len(d) == 11:
        _el(pai, "CPF", d)
    else:
        raise ValueError(f"Documento inválido (esperado CNPJ ou CPF): {doc!r}")


def _valida_entrada(dps: DPS) -> list[str]:
    erros = []
    p = dps.prestador
    if not dv_cnpj_valido(p.cnpj_ou_cpf) and not dv_cpf_valido(p.cnpj_ou_cpf):
        erros.append("CNPJ/CPF do prestador com dígito verificador inválido")
    if p.op_simp_nac == "3" and not p.reg_ap_trib_sn:
        erros.append("regApTribSN é obrigatório quando opSimpNac = 3 (ME/EPP)")
    if p.op_simp_nac not in {"1", "2", "3"}:
        erros.append("opSimpNac deve ser 1, 2 ou 3")
    if len(so_digitos(p.endereco.c_mun)) != 7:
        erros.append("cMun do endereço do prestador deve ter 7 dígitos")
    if dps.tomador and dps.tomador.cnpj_ou_cpf:
        t = dps.tomador
        if not (dv_cnpj_valido(t.cnpj_ou_cpf) or dv_cpf_valido(t.cnpj_ou_cpf)):
            erros.append("CNPJ/CPF do tomador com dígito verificador inválido")
    if len(so_digitos(dps.servico.c_trib_nac)) != 6:
        erros.append("cTribNac deve ter 6 dígitos")
    if dps.v_serv <= 0:
        erros.append("vServ deve ser maior que zero")
    if dps.iss.trib_iss == "1" and dps.iss.p_aliq is None:
        # alíquota é parametrizada pelo município no fluxo regular; aviso, não erro
        pass
    return erros


def build_dps_xml(dps: DPS) -> bytes:
    erros = _valida_entrada(dps)
    if erros:
        raise ValueError("; ".join(erros))

    dh = dps.dh_emi or datetime.now(TZ_BRASILIA)
    dh = dh.astimezone(TZ_BRASILIA).replace(microsecond=0)
    dh_str = dh.isoformat()

    p = dps.prestador
    s = dps.servico
    cmun_emi = so_digitos(dps.c_mun_emissor)
    doc_prest = so_digitos(p.cnpj_ou_cpf)

    root = etree.Element(f"{{{NS}}}DPS", nsmap={None: NS}, versao=VERSAO_LEIAUTE)
    inf = _el(root, "infDPS", Id=id_dps(cmun_emi, doc_prest, dps.serie, dps.n_dps))

    _el(inf, "tpAmb", dps.tp_amb)
    _el(inf, "dhEmi", dh_str)
    _el(inf, "verAplic", VERSAO_APLIC)
    _el(inf, "serie", dps.serie)
    _el(inf, "nDPS", dps.n_dps)
    _el(inf, "dCompet", dps.d_compet.strftime("%Y-%m-%d"))
    _el(inf, "tpEmit", "1")                    # emitente = prestador
    _el(inf, "finNFSe", dps.fin_nfse)
    _el(inf, "cLocEmi", cmun_emi)

    # prestador
    prest = _el(inf, "prest")
    _doc(prest, doc_prest)
    if p.im:
        _el(prest, "IM", p.im)
    _el(prest, "xNome", p.razao_social)
    _endereco_nac(prest, p.endereco)
    if p.fone:
        _el(prest, "fone", so_digitos(p.fone))
    if p.email:
        _el(prest, "email", p.email)
    reg = _el(prest, "regTrib")
    _el(reg, "opSimpNac", p.op_simp_nac)
    if p.op_simp_nac == "3":
        _el(reg, "regApTribSN", p.reg_ap_trib_sn)
    _el(reg, "regEspTrib", p.reg_esp_trib)

    # tomador (opcional)
    if dps.tomador:
        t = dps.tomador
        toma = _el(inf, "toma")
        _doc(toma, t.cnpj_ou_cpf)
        _el(toma, "xNome", t.razao_social)
        if t.endereco:
            _endereco_nac(toma, t.endereco)
        if t.fone:
            _el(toma, "fone", so_digitos(t.fone))
        if t.email:
            _el(toma, "email", t.email)

    _el(inf, "indDest", dps.ind_dest)

    # serviço
    serv = _el(inf, "serv")
    loc = _el(serv, "locPrest")
    _el(loc, "cLocPrestacao", so_digitos(s.c_mun_prestacao))
    cserv = _el(serv, "cServ")
    _el(cserv, "cTribNac", so_digitos(s.c_trib_nac))
    if s.c_nbs:
        _el(cserv, "cNBS", s.c_nbs)
    _el(cserv, "xDescServ", s.x_desc)

    # valores
    val = _el(inf, "valores")
    vsp = _el(val, "vServPrest")
    _el(vsp, "vServ", fmt_dec(dps.v_serv))
    trib = _el(val, "trib")
    tm = _el(trib, "tribMun")
    _el(tm, "tribISSQN", dps.iss.trib_iss)
    _el(tm, "tpRetISSQN", dps.iss.tp_ret_issqn)
    if dps.iss.p_aliq is not None:
        _el(tm, "pAliq", fmt_dec(dps.iss.p_aliq))
    # totais aproximados de tributos (Lei 12.741/2012): choice vTotTrib | pTotTrib | indTotTrib
    _el(_el(trib, "totTrib"), "indTotTrib", "0")

    return etree.tostring(root, xml_declaration=True, encoding="UTF-8")


# ---------------------------------------------------------------- validação

_schema_cache: Optional[etree.XMLSchema] = None


def _schema() -> etree.XMLSchema:
    global _schema_cache
    if _schema_cache is None:
        doc = etree.parse(str(XSD_DIR / "DPS_v1.02.xsd"))
        _schema_cache = etree.XMLSchema(doc)
    return _schema_cache


def validar_xsd(xml_bytes: bytes) -> list[str]:
    """Retorna a lista de erros do XSD (vazia = válido)."""
    doc = etree.fromstring(xml_bytes)
    sch = _schema()
    if sch.validate(doc):
        return []
    return [f"linha {e.line}: {e.message}" for e in sch.error_log]
