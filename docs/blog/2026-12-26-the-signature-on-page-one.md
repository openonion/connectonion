# The signature on page one

*2026-12-26*

Sending a contract is quick. The slow part is asking, a week later, who still has not signed. `co docusign` and `co esign` do both, and leave the signing to people.

e签宝, a large signing service in China, publishes a small server that agents can use. We planned to call it, and read its code first. It uploads the file, names the signer and adds a signature box. The box always goes to page 1, 100 points from the left and 100 from the bottom.

Contracts are usually signed on the last page. Ours was a three-page test PDF, and the box would have landed at the foot of the first. So `co esign` talks to e签宝's documented interface itself. The signer chooses the place, or you name it:

```bash
co esign send contract.pdf --to 13800000000 --at 3,300,120
```

`co` opens the PDF before it uploads anything. Asking for page 4 of our three pages is refused on your own computer.

DocuSign gave us a different gap. A template there has roles, such as Tenant and Landlord. If an agent names only the tenant, somebody should notice before the email goes out. `co docusign prepare` compares the names with the template and stops when a role is empty. The preview then lists every person in signing order and says whose inbox gets the email first.

We checked the DocuSign side by running DocuSign's own Python library through the same steps and comparing what both sent. All seven kinds of request were the same.

Neither command can sign. A signature has to be the person's own act.

Both are experimental. If one goes wrong, write to aaron@openonion.ai with the command and what it printed.
