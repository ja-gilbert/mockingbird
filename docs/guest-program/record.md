# How the result of a guest program is recorded

A guest is somebody who had never seen this chip and wrote a program for it
from the documents ([the request](README.md)). This page says what I write
down, where it goes, and what I will and will not claim from it. It was
fixed before anybody was asked.

## What is kept

Each guest gets a folder, docs/guest-program/results/ and a name of their
choice, with these files.

- **program.s: the program as it was sent.** Not a character is changed. Its
  SHA-256 is in the result file. If it is repaired later, by the guest or by
  me, the repaired version is a second file with a line that says who
  changed what and why. The first one stays.
- **run.txt: the command line the guest gave and its output,** as the guest
  sent them, and beside them the output of the same command when I run it.
- **form.md: the guest's form, word for word.** Time spent, what they
  opened, where the documents let them down, what they had to guess. Only
  the name is left out, if they asked for that.
- **questions.md: every question the guest asked me and every answer,** in
  order and with dates, copied from where they were asked. If I answered
  with something that is not in the documents, the answer says so.
- **result.md: my check,** described below.

## What the guest saw and what help they got

The result file states both, from the form and from my own record:

- the tag they worked from, and that the folder docs/guest-program at that
  tag is everything I gave them;
- which files they say they opened beyond the reading list, and above all
  whether they read the model, the tests or the Verilog to find something
  out;
- every answer of mine, as above;
- what tools they used, and what an AI assistant wrote if one was used;
- what they knew before: the protocol, other chips of this kind.

I do not know what a guest did beyond what they tell me, and the result
file says that too.

## My check

I run the program with the guest's command on the tag they used and go
through the lines under "Works" for their protocol in
[protocols.md](protocols.md), one by one: met, not met, or not shown by this
run. Then three more things, each reported whatever comes out:

- the same run on the chip as it is when I submit it, if the chip has
  changed since the tag;
- the program on the Verilog, through the chip bench that compares every pad
  with the model on every clock, because the guest only had the model;
- a decoder that I did not write, where one exists for the protocol.

The result is one of four words, by these rules and not by how I feel about
it:

| Word | Means |
|---|---|
| works | every line under "Works" is met, with the program as sent |
| works in part | some lines are met; the file lists which are not |
| does not work | the lines about the message itself are not met |
| not finished | the guest stopped; the file says where and why, in their words |

## What gets published

Everything above, for every guest, whatever the result. If three people try
and one program works, all three are in the repository and in the write-up.
If nobody answers, the write-up says where I asked, when, and that nobody
did.

A guest can take their name off, or their whole result back, until the day I
submit, January 18, 2027.

## What I will claim, and what not

One or two people are not a measurement. The write-up will say what
happened: who, in a few words of background, wrote which program in how many
hours, with how many questions, and where the documents failed them. It will
not say that the documents are sufficient, or that anybody can program the
chip in an evening.

A document that I change because of a guest's finding is changed afterwards,
in a commit that names the finding. The guest's result stands against the
documents as they were.

## Before a person saw it

Claude wrote the request, the list of protocols, the form, this page and
mockingbird/run.py. Before any person was asked, two sessions of Claude that
had not been shown the chip tried the request from a fresh copy of the
repository, to find broken steps. The request and the command were repaired
from what they found. The documents of the chip were left as they were.

What those sessions tripped over in the documents is written down, with
their programs. I keep that file back until the guests are done, so that
nobody reads it first, and publish it with the results as
docs/guest-program/first-try.md. So that it can be seen then that it was not
changed in between, its SHA-256 is here:

    432e3b3286d4ce4b9b4d08e8493a07e6793d950520f9128e0752df6c4e977247

That trial is not a result. An AI model reading documents is not the
question here.

*Written by Claude; see docs/ai-use.md.*
