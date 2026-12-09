---
id: troubleshooting-ai-output-quality-pt
translation_of: troubleshooting-ai-output-quality
lang: pt
title: Como melhorar a qualidade do texto da IA
category: troubleshooting
tags: [qualidade da ia, resposta errada, alucinação, modo fundamentado, idioma, tom, tamanho]
sensitive: false
last_reviewed: 2026-12-09
---

# Como melhorar a qualidade do texto da IA

A IA pode errar. Sempre revise o texto gerado antes de enviar ou publicar.

## A IA inventa fatos

Modelos de IA às vezes escrevem coisas que parecem certas mas estão erradas (é o que se chama de alucinação).

1. Ative o **Grounded mode** (modo fundamentado) na caixa de IA. Nesse modo, o Hefstai só responde com base nos arquivos que você anexou e coloca uma citação em cada afirmação. Se a resposta não estiver nos arquivos, ele avisa.
2. Anexe os arquivos de origem que você quer que ele use.
3. Peça citações na sua instrução, por exemplo "Cite a página de cada número".

O Grounded mode está disponível no Starter, no Pro e no Business.

## A resposta vem no idioma errado

A IA responde no idioma da sua instrução. Para forçar um idioma, inclua isso na instrução ("Responda em português") ou defina um padrão em **Settings > Account > AI language** (Configurações > Conta > Idioma da IA).

## O texto está longo demais, curto demais ou com o tom errado

- Diga o tamanho que você quer: "em 3 tópicos", "em menos de 150 palavras".
- Escolha um tom pronto (Formal, Friendly, Direct, Persuasive) na caixa de IA.
- Dê um exemplo do estilo de que você gosta.
- Use o **Brand voice** (Pro e Business) para salvar uma vez as regras de estilo da sua empresa e aplicá-las em todas as gerações.

## O resumo deixa de fora partes importantes de um arquivo longo

Resumos de arquivos muito longos são condensados. Pergunte sobre uma seção ou um intervalo de páginas específico ("Resuma as páginas 20 a 35"). Arquivos com mais de 500 páginas não são suportados (veja [Como resolver erros no envio de arquivos](17-erros-no-envio-de-arquivos.md)).

## Gerar de novo ou editar

Clicar em **Regenerate** (Gerar de novo) cria uma nova versão e usa créditos de novo. Para mudanças pequenas, selecione o texto e use **Rewrite** (Reescrever), que custa 1 crédito.

## Reportar uma resposta ruim

Clique no ícone de polegar para baixo embaixo de uma geração e descreva o problema. Os relatos nos ajudam a melhorar; eles não devolvem créditos.
