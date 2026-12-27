# The search that stopped at the first drawer

Ask `co wechat search 合同` for a contract you discussed three years ago, and
it could answer "No messages contain 合同." The message was on the Mac. The
command had not looked where it was, and did not say so.

WeChat for Mac encrypts each database with its own key. Move your history over
from your phone and it writes new databases, whose keys nobody has captured
yet. On one Mac that was ten databases out of eleven. The search opened the
one it could and reported what it found there as the answer.

We had already met this problem in `co rem`. WeChat keeps its own search index
in a separate file, and a key for that file opens the text of everything it has
indexed. REM had read it for a month. The command an agent actually types had
not been moved over.

Moving it turned up three smaller versions of the same mistake. Search looked
at the newest 3,000 messages of each chat and stopped. `read` printed a chat
from the first database that had it, although a long chat is spread over
several. A quoted reply, which is how many people answer each other, was
skipped because WeChat files it under the same type as a link.

Each of these returned a neat list. That is what made them hard to notice: a
short answer and a complete answer look the same.

Now both commands go through every database that opens and fill the rest from
the index. When a database had to be skipped, the last lines name it, say
whether the index covered for it, and give the command that captures its key.
A list cut by `--limit` says how many messages there were.

We tested this on encrypted databases built for the purpose, with invented
chats. A search over 600,000 made-up messages took about six seconds on a
cloud machine. The layout of the real index comes from an earlier read of one
Mac, so a WeChat update could still move it. If that happens the command says
it does not know the layout, instead of finding nothing.
