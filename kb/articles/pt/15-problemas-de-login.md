---
id: troubleshooting-login-pt
translation_of: troubleshooting-login
lang: pt
title: Como resolver problemas de login
category: troubleshooting
tags: [login, não consigo entrar, bloqueada, link mágico, sso, cookies, e-mail não chegou]
sensitive: false
last_reviewed: 2026-12-09
---

# Como resolver problemas de login

Siga os passos que combinam com o que aparece para você.

## "Incorrect email or password" (e-mail ou senha incorretos)

1. Confira se você está usando o e-mail com que se cadastrou.
2. Se você se cadastrou com Google ou Microsoft, use esse botão em vez da senha.
3. Redefina sua senha (veja [Redefinição de senha e formas de login](../07-password-and-login-methods.md)).

## "Account temporarily locked" (conta bloqueada temporariamente)

Depois de **10 tentativas de login erradas**, a conta fica bloqueada por **15 minutos**. Espere e tente de novo, ou redefina sua senha. O suporte não consegue desbloquear a conta antes disso.

## Não recebo o e-mail de confirmação ou de redefinição

1. Espere 5 minutos e confira as pastas de spam, lixo eletrônico e promoções.
2. Procure `hefstai.com` na sua caixa de entrada.
3. Se sua empresa filtra e-mails, peça à equipe de TI para liberar mensagens de `hefstai.com`.
4. Peça um novo e-mail. Só o link mais recente funciona.

## O login único (SSO) falha

O SSO é configurado pelo admin do workspace da sua empresa. Erros como "User not assigned" ou "SAML response invalid" precisam ser corrigidos no seu provedor de identidade (por exemplo Okta ou Entra ID). Fale primeiro com o admin de TI da sua empresa.

## A página fica carregando ou entra em loop de redirecionamento

1. Limpe os cookies de `hefstai.com` ou tente uma janela anônima.
2. Desative extensões do navegador que bloqueiam cookies ou scripts.
3. Confira se o seu navegador é compatível (veja [Idiomas e navegadores compatíveis](../19-supported-languages-and-browsers.md)).

## O código de dois fatores não é aceito

Os códigos mudam a cada 30 segundos. Confira se o horário do seu celular está configurado para atualizar automaticamente. Se você perdeu o celular, veja [Autenticação de dois fatores e recuperação de conta](../08-two-factor-authentication.md).

## Ainda com problema?

Fale com o suporte informando o e-mail que você usa, a mensagem de erro exata e o horário em que aconteceu. Nunca envie sua senha.
