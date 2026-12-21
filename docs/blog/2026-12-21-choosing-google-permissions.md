# Why did my inbox ask for YouTube?

I wanted to read an email. I ran `co auth google` in an isolated terminal, chose an account, and Google warned me that the app was unverified. I went back to safety.

The application was already in production. The more revealing evidence was the list sent to Google. The request included ten permissions, among them access to YouTube, Drive and contacts. The CLI had left the permissions field out. The server understood that omission as a request for every default tool.

That same server already accepted a short list. We put a checklist in front of it and started with every box empty. Trying the opposite case exposed another assumption. A person who picked only Send could still be stopped at the Gmail command because it expected to read the inbox. A direct send now checks for permission to send. A reply still needs the original message.

I picked Gmail read access and Calendar read access in a terminal and inspected the URL the live service returned. It contained those two choices, the account email and basic profile. The setting that combines previous grants was off. I stopped before opening that URL.

Google can still show a warning for a selected permission pending review. Now a user can see what they are about to request and leave the rest unchecked.
