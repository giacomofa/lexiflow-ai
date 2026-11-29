# Base pública ampliada

Os 24 PDFs desta base **não são versionados**. São documentos publicados por
órgãos públicos, mas alguns trazem CPF e endereço de pessoas físicas, e este
repositório não deve republicar esses dados.

Para reconstruir a base, na raiz do projeto:

```bash
python -m eval.download_base_publica
```

Cada arquivo tem endereço de origem e SHA-256 em `eval/gabarito.json`. Se um
portal recusar o download automatizado, baixe pelo navegador a partir do campo
`source`, salve nesta pasta com o nome indicado em `file_path` e confira com:

```bash
python -m eval.download_base_publica --verificar
```

Em 29/11/2026, uma checagem só de cabeçalhos (sem baixar o arquivo) recebeu
recusa (HTTP 403) dos endereços em `gov.br` e "não encontrado" (HTTP 404) no
endereço do edital da CODATA. Quem já tem os arquivos não é afetado.
