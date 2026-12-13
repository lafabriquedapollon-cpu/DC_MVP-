#!/usr/bin/env bash
# Source only in the disposable hosted runner before its isolated namespace.
[[ "$GITHUB_ACTIONS" == true && "$lab" == "$RUNNER_TEMP"/dc-rehearsal.* && "$ns" == dc-rehearsal-* ]] || exit 1
ca="/usr/local/share/ca-certificates/dc-e8-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT.crt"
cleanup_outer() {
  sudo ip netns del "$ns" 2>/dev/null || true
  sudo rm -f -- "/etc/netns/$ns/hosts"
  sudo rmdir "/etc/netns/$ns" 2>/dev/null || true
  if sudo test -f "$ca"; then
    sudo rm -f -- "$ca"
    sudo update-ca-certificates >/dev/null
  fi
  rm -rf -- "$lab" "$RUNNER_TEMP/dc-ui-tools"
}
trap cleanup_outer EXIT
# Unique synthetic CA, trusted only on this disposable hosted runner.
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj "/CN=DC-E8 ephemeral CI CA" -addext 'basicConstraints=critical,CA:TRUE,pathlen:0' -addext 'keyUsage=critical,keyCertSign,cRLSign' -keyout "$lab/pwa-ca.key" -out "$lab/pwa-ca.crt" >/dev/null 2>&1
openssl req -new -newkey rsa:2048 -nodes -subj /CN=digitalcrown.local -keyout "$lab/pwa-tls.key" -out "$lab/pwa-tls.csr" >/dev/null 2>&1
printf 'basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nsubjectAltName=DNS:digitalcrown.local\n' > "$lab/pwa-tls.ext"
openssl x509 -req -in "$lab/pwa-tls.csr" -CA "$lab/pwa-ca.crt" -CAkey "$lab/pwa-ca.key" -CAcreateserial -days 1 -extfile "$lab/pwa-tls.ext" -out "$lab/pwa-tls.crt" >/dev/null 2>&1
openssl verify -CAfile "$lab/pwa-ca.crt" -verify_hostname digitalcrown.local "$lab/pwa-tls.crt"
rm -f -- "$lab/pwa-ca.key" "$lab/pwa-tls.csr" "$lab/pwa-ca.srl" "$lab/pwa-tls.ext"
sudo install -m 644 "$lab/pwa-ca.crt" "$ca"
sudo update-ca-certificates >/dev/null
