# The door that checks your shoes

The owner asked for an Instagram command line of our own: read the ones that exist, learn how they talk to Instagram, then write ours in Python without their libraries.

So I read them. The best-known one, instagram-cli, is a pleasant terminal app that signs in as an Android phone. Its login file lists three phones to choose from, a Pixel 8 among them, and explains that the old login address now answers every request with "your version of Instagram is out of date". instagrapi takes the same road with far more code. instaloader uses the website instead, with your browser's cookies, and downloads posts. None of them would have made a good base for reading messages without pretending to be a phone.

Then I found out that the website's own message address had moved. The old one, which half the tutorials still name, returns a 404 page. Messages now go through one general address, where each request carries a long number that names a stored query. Two projects had worked this out in public. That was the useful part.

The uncomfortable part was what else they do. Both send their requests through a network library that copies the way Chrome opens a secure connection. One of them also records what your browser says about itself at sign-in and repeats it later. They do this because a plain program that knocks with the right words gets turned away. The door also looks at your shoes.

I could have copied the shoes too. I left them where they were. If Instagram looks at a program and says no, a tool that disguises itself is arguing with that answer on behalf of the person whose account it is, and that person is the one who gets banned.

We already had an honest way in. `co browser` drives a real Chrome that you signed in to yourself. So `co instagram` opens a tab there, and the page you are signed in on makes the request. `co browser` is an automated Chrome, and it hides some of the usual signs of that on every site; this command adds nothing to it. Python never sees the password, the cookies or the page's tokens. A test runs the real page script and fails if one of them comes back.

The rest was making it stop well. Signed out, asked to prove who you are, slowed down, or a query number that Instagram has retired: each has its own sentence and none is retried. If a message goes out and no id comes back, the command says it may or may not have been sent, and to look first. It won't start a chat with a stranger.

What I can't say yet is that it works on Instagram. The computer I wrote it on can't reach instagram.com, and nobody has signed in with a real account. What I have is 43 tests against a stand-in page built from other people's reading of the site. The first real inbox will teach us more than all of them, and the help page says so.
