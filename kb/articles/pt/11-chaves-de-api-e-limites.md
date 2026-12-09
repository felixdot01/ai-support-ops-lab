---
id: api-keys-and-rate-limits-pt
translation_of: api-keys-and-rate-limits
lang: pt
title: Chaves de API e limites de requisições
category: faq
tags: [api, chave de api, limite de requisições, 429, desenvolvedores]
sensitive: false
last_reviewed: 2026-12-09
---

# Chaves de API e limites de requisições

A API do Hefstai permite gerar, reescrever e resumir textos a partir do seu próprio software. Ela está disponível nos planos **Pro** e **Business**.

## Criar uma chave de API

1. Acesse **Settings > Developers > API keys** (Configurações > Desenvolvedores > Chaves de API). Só Owners e Admins têm acesso.
2. Clique em **Create key** (Criar chave), dê um nome e escolha a validade (30 dias, 90 dias, 1 ano ou sem validade).
3. Copie a chave. **Ela aparece uma única vez.** Se você perder a chave, exclua e crie uma nova.

Não coloque chaves em repositórios de código nem em código que roda no navegador. Guarde em variáveis de ambiente ou em um gerenciador de segredos.

## Trocar ou revogar uma chave

Crie uma chave nova, atualize seu software e depois exclua a chave antiga em **Settings > Developers > API keys**. Chaves excluídas param de funcionar em até um minuto.

Se uma chave pode ter vazado, exclua na hora. Não é preciso falar com o suporte antes.

## Limites de requisições

| Plano | Requisições por minuto | Requisições simultâneas |
|---|---|---|
| Pro | 60 | 5 |
| Business | 300 | 20 |

Quando você passa do limite, a API responde **HTTP 429 Too Many Requests** com um cabeçalho `Retry-After`, que diz quantos segundos esperar. Use backoff exponencial no seu código.

As requisições à API usam os mesmos créditos que o app (veja [Créditos de IA e limites de uso](03-creditos-de-ia-e-limites-de-uso.md)). Quando os créditos acabam, a API responde **HTTP 402 Payment Required**.

## Erros comuns da API

| Código | Significado |
|---|---|
| 401 | Chave de API ausente, errada ou excluída |
| 402 | Sem créditos |
| 403 | Seu plano não inclui a API |
| 413 | Requisição ou arquivo grande demais |
| 429 | Limite de requisições atingido |
| 500 ou 503 | Problema do nosso lado; tente de novo mais tarde e confira a página de status |

A referência completa da API está em `hefstai.com/docs/api`.
