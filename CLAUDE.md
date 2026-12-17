# NFS-e ResolveJá — instruções para o Claude Code

Sistema de emissão de NFS-e (padrão nacional, Sefin Nacional) da ResolveJá Contabilidade
(CNPJ 56.435.503/0001-44, Cruz das Almas/BA). Responsável: Diego Peixoto de Oliveira.
Idioma do produto, da interface e dos comentários: português do Brasil.

## Regras que não podem ser quebradas

1. **Nunca** commitar, colar, logar ou devolver em resposta: certificado (.pfx/.p12/.pem),
   senha do certificado, token da API, CPF/CNPJ reais de clientes em arquivos de teste.
   Segredos ficam só nas variáveis de ambiente da Vercel.
2. **Produção fiscal é irreversível.** Nunca mudar `NFSE_AMBIENTE` para `producao` nem usar
   `tp_amb = "1"` sem pedido explícito do Diego, dado na conversa, com a nota já revisada.
3. Padrão do envio: `NFSE_AMBIENTE=restrita` e `tp_amb="2"`. O código recusa mistura dos dois.
4. Não gerar nota com dados fictícios para clientes reais. Testes usam a própria ResolveJá
   ou um CPF/CNPJ que o Diego confirmar.
5. Certificado de teste (gerado por `teste_cert/gerar_cert_teste.py`) só serve para testar
   o caminho técnico. Nunca usar o certificado de um cliente sem procuração/autorização.
6. Antes de qualquer commit que mude a geração do XML, rodar a validação XSD (ver "Testes").

## Estado atual (dez/2026)

Pronto e no ar (Vercel, deploy automático a cada push em `main`):
- `POST /api/dps` (função Python em `api/dps.py`): recebe JSON, monta a DPS (`dps_nfse.py`),
  valida no XSD 1.02 (`xsd/1.02/`), assina XMLDSig com A1 (`assinatura.py`) e, se
  `"enviar": true`, envia para a SEFIN (`transmissao.py`, mTLS com o certificado).
- Página de teste em `public/index.html` (formulário com JSON + token).
- Autenticação: `Authorization: Bearer <NFSE_API_TOKEN>`.
- Variáveis na Vercel: `NFSE_API_TOKEN`, `NFSE_CERT_PFX_B64`, `NFSE_CERT_SENHA`,
  `NFSE_AMBIENTE` (opcional, padrão `restrita`).

Situação do último teste: a DPS foi montada e assinada, mas a SEFIN respondeu
403 ("Access is denied") porque o certificado usado era de teste. Falta o certificado A1
novo da ResolveJá, cadastrado na Vercel.

Dados fixos da ResolveJá (usados nos testes):
- Prestador: CNPJ 56435503000144, RESOLVEJA CONTABILIDADE, Simples ME (`op_simp_nac` = "3"),
  PC Senador Themistocles, 502, Sala 04 Terreo, Centro, CEP 44380000.
- Município (IBGE): Cruz das Almas = 2909802.
- Código de tributação nacional (contabilidade, item 17.19 LC 116): 171901.

## Contrato da API

Entrada (JSON, exemplo em `public/index.html`):
- `c_mun_emissor`, `serie`, `n_dps`, `d_compet` (AAAA-MM-DD)
- `prestador`: `cnpj_ou_cpf`, `razao_social`, `op_simp_nac` (1/2/3), `reg_esp_trib`,
  `reg_ap_trib_sn` (obrigatório se op_simp_nac=3), `im` (opcional), `endereco`
- `tomador` (opcional): `cnpj_ou_cpf`, `razao_social`, `endereco`
- `servico`: `c_mun_prestacao`, `c_trib_nac` (6 dígitos), `x_desc`, `c_nbs` (opcional)
- `v_serv` (número), `iss`: `trib_iss`, `tp_ret_issqn`, `p_aliq` (opcional)
- `tp_amb` ("2" restrita, "1" produção), `ind_dest` (padrão "0"), `enviar` (bool)

Saída:
- 200 `{ok: true, erros_xsd: [], xml_assinado_b64, ambiente, sefin_status, sefin_resposta}`
- 422 quando o XSD ou a assinatura falham; 400 para entrada inválida (mensagem curta);
  401 sem token; 500 "falha interna" (nunca vazar detalhes internos).

## Lacunas conhecidas (não resolver sem confirmar)

- **Envelope do envio para a SEFIN:** hoje `{"dpsXmlGZipB64": base64(gzip(xml))}`. Não está
  confirmado na documentação; confirmar pela resposta da produção restrita.
- **Grupo IBS/CBS** não é montado. Notas que exigem o grupo serão rejeitadas.
  Implementar só depois de consultar a tabela de cClassTrib/cIndOp e confirmar com o Diego.
- **Inscrição municipal** do prestador não é enviada (opcional no teste).
- **Consulta, DANFSe (PDF), cancelamento e eventos** ainda não existem.
- O código 171901 veio de sites que replicam a tabela oficial; conferir no Anexo I
  antes de emitir de verdade.

## Roadmap (ordem)

1. **Teste na restrita com o certificado novo da ResolveJá.** Objetivo: a SEFIN aceitar a
   primeira nota de teste e devolver a chave de acesso. Só então avançar.
2. **Tela de emissão** (uma nota por vez) com lista das notas emitidas e status.
   Pode começar como página estática em `public/`, sem framework.
3. **Banco de dados** (Supabase sugerido): prestadores, tomadores, séries/numeração de DPS,
   notas (status, XML assinado, resposta da SEFIN). Numeração única por prestador e série.
4. **Importação de planilha** da rotina do escritório para emissão em lote, com pré-visualização
   e confirmação antes de enviar.
5. **Certificados por CNPJ:** cofre seguro (nunca em código). Emitir para cliente só com
   procuração eletrônica válida ou certificado do próprio cliente.
6. **Consulta de NFS-e, DANFSe (PDF), cancelamento e eventos.**
7. **Grupo IBS/CBS** quando o cálculo for definido.

## Como trabalhar neste repositório

- Ambiente: Python 3.11+. Dependências em `pyproject.toml` (a Vercel instala só delas).
- Testes locais de geração e assinatura: usar `teste_cert/` com certificado de teste.
  Nunca usar `.pfx` real em testes locais ou no repositório.
- Validar a DPS no XSD antes de qualquer envio (`dps_nfse.validar_xsd`).
- Mudanças de lógica fiscal (alíquota, código de serviço, regime, IBS/CBS) pedem confirmação
  do Diego antes de implementar.
- Commits pequenos, em português. O push em `main` dispara deploy na Vercel; testar antes.
- Ao alterar variáveis de ambiente, lembrar de fazer redeploy.

## Primeiro pedido sugerido ao Claude Code

"Leia o CLAUDE.md. Quero a tela de emissão de uma nota por vez, com lista das notas enviadas
e status, sem mudar a geração da DPS. Comece pelo roteiro do item 2 do roadmap e me mostre o
plano antes de codar."
