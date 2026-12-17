"""
Assinatura XMLDSig da DPS (enveloped, sobre o atributo Id de infDPS), com certificado A1 (.pfx).

Uso:
    export NFSE_CERT_SENHA='...'          # senha do .pfx, somente por variável de ambiente
    xml_assinado = assinar_dps(xml_bytes, "/caminho/certificado.pfx")

O .pfx e a senha nunca são gravados nem impressos por este módulo.
"""
from __future__ import annotations

import os
from pathlib import Path

from cryptography.hazmat.primitives.serialization import pkcs12
from lxml import etree
from signxml import XMLSigner, XMLVerifier, methods

NS_DS = "http://www.w3.org/2000/09/xmldsig#"


def _carregar_pfx(caminho: str | Path, senha: bytes):
    dados = Path(caminho).read_bytes()
    chave, cert, _extras = pkcs12.load_key_and_certificates(dados, senha)
    if chave is None or cert is None:
        raise ValueError("PFX sem chave privada ou certificado")
    return chave, cert


def assinar_dps(xml_bytes: bytes, caminho_pfx: str | Path,
                senha: str | None = None) -> bytes:
    """Assina o infDPS (XMLDSig enveloped, RSA-SHA256, C14N exclusivo, digest SHA-256)."""
    if senha is None:
        senha = os.environ.get("NFSE_CERT_SENHA")
    if not senha:
        raise RuntimeError("Defina NFSE_CERT_SENHA no ambiente (senha do certificado)")
    chave, cert = _carregar_pfx(caminho_pfx, senha.encode())

    root = etree.fromstring(xml_bytes)
    inf = root.find(f"{{{root.nsmap[None]}}}infDPS")
    if inf is None or not inf.get("Id"):
        raise ValueError("infDPS sem atributo Id")

    signer = XMLSigner(
        method=methods.enveloped,
        signature_algorithm="rsa-sha256",
        digest_algorithm="sha256",
        c14n_algorithm="http://www.w3.org/2001/10/xml-exc-c14n#",
    )
    # A assinatura vai logo após infDPS (ds:Signature minOccurs=0 em TCDPS).
    assinado = signer.sign(
        inf,
        key=chave,
        cert=cert.public_bytes(serialization_encoding()),
        reference_uri=f"#{inf.get('Id')}",
        id_attribute="Id",
    )
    # signxml devolve o elemento assinado (infDPS com ds:Signature dentro); reposicionamos a
    # assinatura como irmã de infDPS, como o leiaute exige.
    sig = assinado.find(f"{{{NS_DS}}}Signature")
    assinado.remove(sig)
    root.append(sig)
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8")


def serialization_encoding():
    from cryptography.hazmat.primitives.serialization import Encoding
    return Encoding.PEM


def verificar_assinatura(xml_bytes: bytes, cert_pem: bytes) -> bool:
    """Confere a assinatura com o certificado público (PEM)."""
    root = etree.fromstring(xml_bytes)
    XMLVerifier().verify(root, x509_cert=cert_pem, id_attribute="Id")
    return True
