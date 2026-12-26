# The certificate that names nobody

Take a new Synology NAS out of the box, plug it in, and run `co syno login` with its address on your network. It failed, and nothing you could type would fix it.

The NAS ships with a certificate that Synology made at the factory. It says it belongs to "synology". It does not say `192.0.2.10`, because no factory knows your network. And it is signed by an authority your computer has never heard of. So it fails twice: unknown signer, wrong name. The error told you to use `--ca-cert`. That answers the first problem and can never answer the second.

Turning the checks off would have been one line. It would also hand your NAS password to anything on the network that answers at that address.

ssh solved this long ago. The first time you meet a machine, it shows you a fingerprint and asks. After that, it only talks to that machine. `co syno login` now does the same. When the usual checks fail, it prints the SHA-256 fingerprint of the certificate and asks once. Say yes, and that one certificate is saved in that one profile. A script gets the fingerprint in the error, and passes it back with `--trust-cert` after someone has compared it.

If the NAS later shows a different certificate, the command stops before the password leaves your computer, and says that the certificate changed. It might be you, renewing it in DSM. It might not.

An expired certificate is still refused, even one you accepted. And with QuickConnect nothing changes: those addresses have real certificates.

The first question is still the weak one, as it is with ssh. If someone is in the middle on the very first login, the fingerprint you see is theirs. That is why it says to compare, and why an agent is told to show you the fingerprint and never to say yes for you.
