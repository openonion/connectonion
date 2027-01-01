# What does summary-prod mean?

Two teams can call their Azure deployment `summary-prod` and serve different models. A router that tries to recognise a model by that name has too little information. Keeping the provider in `azure/summary-prod` lets the router choose the client and leave the deployment name to Azure.

Bedrock has a similar wrinkle. A regional inference profile can look very different from a short model name. The Bedrock adapter expands a few known aliases and passes other identifiers through unchanged. A team can try a new inference profile without waiting for a change to the router.

There is a cost to keeping those names opaque. Token counts come from the provider, but the local price table may have no entry for a deployment. Check the estimate against the provider bill before using it for a budget.

The local tests exercise both routing paths without a cloud account. Two tests let the AWS SDK build a request and intercept it before it leaves the process. They check the authentication headers for both a signed request and a bearer token.
