# Test certificates

Valid until 2046, regenerate with:

```
openssl req -x509 -newkey rsa:2048 -nodes -sha256 -days 7300 -keyout ca.key -out ca.crt -subj '/CN=mojo.py Test CA' \
  -addext 'basicConstraints=critical,CA:TRUE' -addext 'keyUsage=critical,keyCertSign,cRLSign'
openssl req -newkey rsa:2048 -nodes -sha256 -keyout server.key -out server.csr -subj '/CN=localhost'
printf 'basicConstraints=CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nsubjectAltName=DNS:localhost,IP:127.0.0.1\nauthorityKeyIdentifier=keyid\nsubjectKeyIdentifier=hash\n' > ext.cnf
openssl x509 -req -in server.csr -CA ca.crt -CAkey ca.key -CAcreateserial -out server.crt -days 7300 -sha256 \
  -extfile ext.cnf
```

The client certificate for mutual TLS was generated the same way:

```
openssl req -newkey rsa:2048 -nodes -sha256 -keyout client.key -out client.csr -subj '/CN=client'
printf 'basicConstraints=CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=clientAuth\n' > ext.cnf
openssl x509 -req -in client.csr -CA ca.crt -CAkey ca.key -CAcreateserial -out client.crt -days 7300 -sha256 \
  -extfile ext.cnf
```
