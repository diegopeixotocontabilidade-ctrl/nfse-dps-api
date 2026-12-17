"""
Envio da DPS assinada para a API SEFIN Nacional (POST /nfse), com autenticação mTLS
usando o certificado A1 da empresa.

Formato do corpo (JSON): {"dpsXmlGZipB64": base64(gzip(xml_assinado))}.
ATENÇÃO: o envelope JSON foi montado a partir do padrão da API; confirmar no ambiente
de produção restrita antes de usar em produção.

O certificado é convertido para arquivos PEM temporários (permissão 0600) só durante a
chamada e apagado em seguida. Nada disso é gravado ou impresso.
"""
from __future__ import annotations

import base64
import gzip
import os
import tempfile

import requests
from cryptography.hazmat.primitives.serialization import (Encoding, NoEncryption,
                                                          PrivateFormat, pkcs12)

AMBIENTES = {
    # ambiente: (URL base da SEFIN, tpAmb esperado na DPS)
    "restrita": ("https://sefin.producaorestrita.nfse.gov.br/API/SefinNacional", "2"),
    "producao": ("https://sefin.nfse.gov.br/SefinNacional", "1"),
}
TIMEOUT = 60


def _montar_payload(xml_assinado: bytes) -> dict:
    gz = gzip.compress(xml_assinado)
    return {"dpsXmlGZipB64": base64.b64encode(gz).decode()}


def _cert_pem_temporario(pfx_bytes: bytes, senha: str):
    chave, cert, _ = pkcs12.load_key_and_certificates(pfx_bytes, senha.encode())
    if chave is None or cert is None:
        raise ValueError("PFX sem chave privada ou certificado")
    arq_cert = tempfile.NamedTemporaryFile(suffix=".pem", delete=False)
    arq_key = tempfile.NamedTemporaryFile(suffix=".pem", delete=False)
    try:
        arq_cert.write(cert.public_bytes(Encoding.PEM))
        arq_key.write(chave.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    finally:
        arq_cert.close()
        arq_key.close()
    return arq_cert.name, arq_key.name


def enviar_dps(xml_assinado: bytes, pfx_bytes: bytes, senha: str, ambiente: str) -> dict:
    """Envia a DPS e devolve {"status": int, "resposta": dict|str}."""
    if ambiente not in AMBIENTES:
        raise ValueError("ambiente deve ser 'restrita' ou 'producao'")
    base, _ = AMBIENTES[ambiente]
    payload = _montar_payload(xml_assinado)
    cert_path, key_path = _cert_pem_temporario(pfx_bytes, senha)
    try:
        r = requests.post(
            f"{base}/nfse",
            json=payload,
            headers={"Accept": "application/json"},
            cert=(cert_path, key_path),
            timeout=TIMEOUT,
        )
    finally:
        for caminho in (cert_path, key_path):
            try:
                os.remove(caminho)
            except OSError:
                pass
    try:
        corpo = r.json()
    except ValueError:
        corpo = r.text[:2000]
    return {"status": r.status_code, "resposta": corpo}
