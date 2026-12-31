# The installed CLI was the old one

`co wecom` searches colleagues and reads and creates to-dos in WeCom (企业微信). It calls Tencent's official `wecom-cli`, which keeps its own login. We store nothing.

I nearly wrote it for the wrong version. The copy on my machine was 0.1.9, and its help listed `todo get_todo_list` and `contact get_userlist`. The current release is 1.3.6. There, the same jobs are `todo list` and `contact users search`, with different fields. In the old one a to-do had `content` and an `end_time`. In the new one it has a `title` and a `deadline` that says whether it is a date or a time.

Everything I could run locally supported the old names, so testing would have agreed with me. The project's current reference did not.

So `co wecom` follows the current reference, and the setup line asks for 1.2.1 or later, the minimum WeCom's own skills require. The old version refuses these commands.

That also means I have not run it against a real account. Upgrading would have changed a login that other tools on this Mac use. The tests check the exact arguments we pass, and the help starts with "Experimental".
