#!/usr/bin/env bash
# Disposable isolated QA certificate only; no real service or credential.
set -euo pipefail
certdir="$1"
umask 077
mkdir -p "$certdir"
test ! -e "$certdir/ca.key" && test ! -e "$certdir/server.key"
openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj '/CN=Disposable NTF QA CA' -addext 'basicConstraints=critical,CA:TRUE' -addext 'keyUsage=critical,keyCertSign,cRLSign' -keyout "$certdir/ca.key" -out "$certdir/ca.pem" 2>/dev/null
openssl req -new -newkey rsa:2048 -nodes -subj '/CN=127.0.0.1' -keyout "$certdir/server.key" -out "$certdir/server.csr" 2>/dev/null
printf 'subjectAltName=IP:127.0.0.1\nbasicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\n' > "$certdir/server.ext"
openssl x509 -req -in "$certdir/server.csr" -CA "$certdir/ca.pem" -CAkey "$certdir/ca.key" -CAcreateserial -days 2 -extfile "$certdir/server.ext" -out "$certdir/server.pem" 2>/dev/null
openssl verify -CAfile "$certdir/ca.pem" -verify_ip 127.0.0.1 "$certdir/server.pem"
