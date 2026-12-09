#!/usr/bin/env bash
# Create the client certificate that Cloudflare presents to the origin (zone-level Authenticated Origin Pulls).
# Run it on YOUR computer, not on the server. It writes, in a new folder with mode 700:
#
#   aop-ca.key       private key of the lab's own CA. Keep it offline (password manager or encrypted disk);
#                    it is only needed to issue the next client certificate.
#   aop-ca.pem       CA certificate (public). Copy it to the server: ~/lab/caddy/certs/aop-ca.pem
#   aop-client.pem   client certificate (public) } paste both into Cloudflare: SSL/TLS > Origin Server >
#   aop-client.key   client private key          } Authenticated Origin Pulls > Zone-level > Upload certificate.
#                                                  Then delete aop-client.key: Cloudflare holds it.
#
#   bash infra/caddy/make-aop-cert.sh ~/hefstai-aop
#
# Why our own CA and not Cloudflare's shared certificate: the shared one is presented for every Cloudflare
# customer, so it proves only "this came through Cloudflare", the same as the IP allowlist. A certificate of
# our own proves "this came through the hefstai.com zone". Nothing here is a secret that belongs in Git.
set -euo pipefail
umask 077

OUT="${1:?usage: make-aop-cert.sh <new folder>}"
CA_DAYS="${CA_DAYS:-3650}"       # 10 years
CLIENT_DAYS="${CLIENT_DAYS:-730}" # 2 years: Cloudflare emails 30 and 14 days before it expires

[[ ! -e "$OUT" ]] || { echo "$OUT already exists; choose a new folder so nothing is overwritten" >&2; exit 1; }
mkdir -p "$OUT"
chmod 700 "$OUT"
cd "$OUT"

openssl req -x509 -newkey rsa:2048 -nodes -sha256 -days "$CA_DAYS" \
  -subj "/O=Hefstai Lab/CN=Hefstai origin-pull CA" \
  -addext "basicConstraints=critical,CA:TRUE,pathlen:0" -addext "keyUsage=critical,keyCertSign,cRLSign" \
  -keyout aop-ca.key -out aop-ca.pem 2> /dev/null

openssl req -newkey rsa:2048 -nodes -sha256 \
  -subj "/O=Hefstai Lab/CN=Cloudflare origin pull for hefstai.com" \
  -keyout aop-client.key -out aop-client.csr 2> /dev/null

printf '%s\n' "basicConstraints=critical,CA:FALSE" "keyUsage=critical,digitalSignature" \
  "extendedKeyUsage=clientAuth" > client.ext
openssl x509 -req -in aop-client.csr -CA aop-ca.pem -CAkey aop-ca.key -CAcreateserial -sha256 \
  -days "$CLIENT_DAYS" -extfile client.ext -out aop-client.pem 2> /dev/null
rm -f aop-client.csr client.ext aop-ca.srl

openssl verify -CAfile aop-ca.pem aop-client.pem > /dev/null
chmod 600 ./*.key
chmod 644 ./*.pem
echo "written to $OUT:"
ls -l "$OUT"
echo "client certificate expires: $(openssl x509 -in aop-client.pem -noout -enddate | cut -d= -f2)"
