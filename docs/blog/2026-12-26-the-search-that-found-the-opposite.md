# The search that found the opposite

*2026-12-26*

An agent gets the question "which small model turns speech into text, and is there data to test it on?" The answers live on Hugging Face and Kaggle, and both have an official command line. We planned one small `co` command for each.

We asked Hugging Face's public search for "speech to text" first, the most downloaded on top. The first three results were called Orpeus_Text_To_Speech, Hindi_Text_To_Speech and Marathi_Text_To_Speech. They do the opposite job. The search compares words in names, and those names hold the same words in another order.

Asked by task, with a limit of 6 billion parameters, the same search began with openai/whisper-small: 242 million parameters and 6.5 million downloads.

Hugging Face's `hf` program can already ask that way. It prints JSON, shows the size of a download before it starts, and installs a skill that teaches agents its commands. A `co hf` would have repeated it. So there is none, and [the guide](../cli/ai-research.md) has the three commands and the warning about names.

Kaggle's program needed more help. We ran version 2.2.6 against a stand-in for its server and told it to answer in JSON:

```
Next Page Token = abc
[
  {
    "ref": "ada/customer-reviews",
```

The first line is no JSON. With nothing found it printed "No datasets found", also no JSON, and said that all went well. `co kaggle` reads both and always answers with one JSON object.

It also looks at the disk before a download, and shows how many tries are left today before it enters a result in a competition.

`co kaggle` is experimental. If it gets a dataset wrong, write to aaron@openonion.ai.
