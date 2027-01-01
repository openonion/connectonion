# AWS Bedrock and Azure OpenAI

Pass a provider prefix to `Agent`, `llm_do`, or `connectonion.core.create_llm`.

## Amazon Bedrock

Install the optional SDK with `pip install 'connectonion[bedrock]'`. Configure an AWS
profile, an IAM role, AWS environment credentials, or `AWS_BEARER_TOKEN_BEDROCK`.
An explicit `api_key` selects bearer authentication for that client.

```python
from connectonion import Agent

agent = Agent("summary", model="bedrock/DeepSeek")
print(agent.input("Summarize the benefits of unit testing in one sentence."))
```

`DeepSeek` and `deepseek-v3` select `deepseek.v3.2`. `deepseek-r1` selects
`us.deepseek.r1-v1:0`. Aliases ignore case. Other model IDs and inference
profiles pass through unchanged, including `bedrock/apac.amazon.nova-lite-v1:0`.

The factory checks `region` or `region_name`, then `BEDROCK_REGION`, `AWS_REGION`,
`AWS_DEFAULT_REGION`, the boto3 session region, and finally `us-east-1`.
Choose a region that supports your model. Bedrock structured output requires
a model that supports forced tool use with Converse. Images use base64 data URLs.

## Azure OpenAI

Set `AZURE_OPENAI_ENDPOINT` to the resource endpoint and `AZURE_OPENAI_API_KEY`
to its key. Replace `summary-prod` with your deployment name.

```python
from connectonion.core import create_llm

llm = create_llm("azure/summary-prod")
reply = llm.complete([{"role": "user", "content": "What is a unit test?"}])
print(reply.content)
```

The factory accepts `azure_endpoint` or `base_url`, `api_key`, and `api_version`.
Explicit values take precedence. Endpoint and key settings also accept the
`AZURE_AI_` and `AZURE_` prefixes in that order. The API version defaults to
`2024-10-21` unless `AZURE_OPENAI_API_VERSION` is set.

Both providers report token usage. Costs are estimates when the model or
deployment name has no entry in ConnectOnion's pricing table.
