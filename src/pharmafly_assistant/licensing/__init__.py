"""Licensing: one program, three licence states, verified offline.

The pieces, in the order the guard uses them:

    public_key   the RSA-2048 public key as two constants, and the build check
    fingerprint  three salted digests in one 64-hex string, two-of-three match
    windows_ids  the five identifiers, read through wmic and the registry
    licence      parse, canonicalise, verify the signature, check the shape
    state        first_run and last_seen in two stores
    guard        the one decision, and the Arabic sentence for each refusal

Nothing here can sign a licence: the shipped program holds the public key and
verifies. The issuer he runs himself is `tools/licence_issue.py`, outside the
package, and the reader that prints a fingerprint is `tools/fingerprint_read.py`,
also outside the package and the only thing that ever prints one.

This file imports nothing on purpose: the separate fingerprint reader pulls in
`fingerprint` and `windows_ids` only, and must not drag the guard or the licence
reader along with it.
"""
