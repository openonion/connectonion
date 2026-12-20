# The Bot got the caption and missed the file

“Can you review this?” makes sense beside a document. Send the same sentence on its own and the Bot has to ask what “this” means.

An older REM Host could accept that sentence and ignore the attachment field. The request succeeded. By the time the client learned anything from the answer, the user’s message had already gone out incomplete.

We needed a way to learn what the other end could do before sending. The client already reads the owner’s live To Do list. That response can carry the actions the running Host understands, including file delivery. It works even when yesterday’s cached notebook still looks current.

We checked both local HTTP and a signed owner read. They returned the same actions, and a visitor could not retrieve them. A client can now keep the file and caption together in the composer when file support is missing. Sending ordinary text still works. One extra fact in a read we already make spares the user a very confusing conversation.
