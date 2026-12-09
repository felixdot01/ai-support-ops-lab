---
id: file-upload-errors-pt
translation_of: file-upload-errors
lang: pt
title: Como resolver erros no envio de arquivos
category: troubleshooting
tags: [upload, envio, arquivo, pdf, código de erro, E101, E102, E103, E104, ocr, digitalizado]
sensitive: false
last_reviewed: 2026-12-09
---

# Como resolver erros no envio de arquivos

## Formatos aceitos

PDF, Word (`.docx`), PowerPoint (`.pptx`), texto simples (`.txt`), Markdown (`.md`) e CSV. Arquivos antigos do Word (`.doc`), imagens, áudio e vídeo não são aceitos.

## Limites de tamanho

| Plano | Tamanho máximo de arquivo |
|---|---|
| Free | 10 MB |
| Starter | 25 MB |
| Pro | 100 MB |
| Business | 250 MB |

Os arquivos podem ter até **500 páginas** em todos os planos.

## Códigos de erro

| Código | Mensagem | O que fazer |
|---|---|---|
| E101 | Arquivo grande demais | Comprima o arquivo, divida em partes ou faça upgrade do plano para ter um limite maior. |
| E102 | Formato não aceito | Salve o arquivo como PDF ou `.docx` e envie de novo. |
| E103 | Arquivo criptografado | Tire a senha do PDF ou do documento e envie de novo. Arquivos protegidos por senha não podem ser lidos. |
| E104 | Tempo de processamento esgotado | O arquivo tem mais de 500 páginas ou é muito complexo. Divida em arquivos menores. |
| E105 | Envio interrompido | Confira sua conexão e tente de novo. Desative VPNs ou proxies que limitam o tamanho do envio. |

## PDFs digitalizados aparecem sem texto

Documentos digitalizados são imagens de texto. O Hefstai lê esses arquivos com reconhecimento de texto (OCR) nos planos **Pro e Business**. No Free e no Starter, as páginas digitalizadas aparecem vazias. Texto escrito à mão não é suportado em nenhum plano.

## O envio pelo Google Drive falha

Reconecte o Google Drive em **Settings > Integrations** (Configurações > Integrações) e confira se o arquivo não está em um drive compartilhado ao qual você perdeu acesso. Veja [Integrações](../10-integrations.md).

## Continua falhando?

Fale com o suporte informando o código de erro, o tipo e o tamanho do arquivo e o horário do envio. Não envie pelo chat arquivos com dados pessoais sensíveis.
