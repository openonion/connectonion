# co docusign and co esign

Send a contract to be signed, and see who has not signed yet. `co docusign` works with DocuSign, `co esign` with e签宝 in mainland China. Neither command can sign.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co docusign templates --search lease                      # your templates and the roles to fill
co docusign prepare <template-id> --to "Sam Lee <sam@example.com>"
co docusign send <draft-id>                               # shows who gets it, and in what order
co docusign send <draft-id> --yes                         # emails them
co docusign status <draft-id>                             # who has signed, who has not

co esign send contract.pdf --to 13800000000 --name 张三    # a preview
co esign send contract.pdf --to 13800000000 --name 张三 --yes
co esign status <flow-id>
```

Add `--demo` to any of them to use the maker's test server.

## DocuSign

### Setup

1. In DocuSign, open Apps and Keys. A free developer account is enough for `--demo`.
2. Create an integration key. Add an RSA key pair to it and save the private key as a file. Add `https://www.docusign.com` as a redirect address.
3. Save the three settings. The User ID is on the same page.

```bash
co env set DOCUSIGN_INTEGRATION_KEY <key>
co env set DOCUSIGN_USER_ID <user-id>
co env set DOCUSIGN_PRIVATE_KEY_FILE ~/keys/docusign.pem
```

The first command prints a link where the user agrees once. A new key works only with `--demo` until DocuSign has taken it live.

### Preparing and sending

`prepare` makes a draft and contacts nobody. Give the name and the email, because the name is printed under the signature. A template with several roles needs one `--to` for each:

```bash
co docusign prepare <template-id> --to "Tenant=Sam Lee <sam@example.com>" --to "Landlord=Ana Wu <ana@example.com>"
```

A role that nobody is named for stops the command.

`send` without `--yes` shows the documents, every person and their order, and says who is emailed at once. The others hear from DocuSign when their turn comes.

`status` prints each person with one of these: not asked yet, asked and has not opened it, opened it and has not finished, signed, done, refused, or the email came back. `waiting_for` names the people whose turn it is.

## e签宝

An app ID belongs to a company, and e签宝 names that company as the sender. A person without a company needs an app ID from one.

```bash
co env set ESIGN_APP_ID <app-id>
co env set ESIGN_APP_SECRET <secret> --secret
```

The test server has app IDs of its own.

`send` takes one PDF and one person. The preview opens the PDF on your computer and uploads nothing. With `--yes`, e签宝 texts the person a link. `--name` is needed when they have never used e签宝.

The signer chooses where the signature goes. To fix the place, give a page and a distance in points from its bottom left corner: `--at 3,300,120`.

## Limits

- What someone signs can bind you or your company. The preview is there for the agent to decide whether to ask its user first.
- Withdrawing a contract and downloading the signed file are done on DocuSign's or e签宝's site.
- `co docusign` starts from a template. Fields that the sender fills in, such as a price, are filled in DocuSign before `send`.
- `co esign` sends to one person with a mobile number in mainland China. Company seals and several signers are not included.

Sources: [DocuSign's Python client](https://github.com/docusign/docusign-esign-python-client), [DocuSign's consent link](https://www.docusign.com/blog/developers/oauth-jwt-granting-consent), [e签宝: start a signing flow](https://open.esign.cn/doc/opendoc/pdf-sign3/su5g42), [e签宝: read a flow](https://open.esign.cn/doc/opendoc/pdf-sign3/xxk4q6). Issue [#4293](https://github.com/openonion/connectonion/issues/4293).
