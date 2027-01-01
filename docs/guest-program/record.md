# How the result of a guest program is recorded

A guest is somebody who had never seen this chip and wrote a program for it
from the documents ([the request](README.md)). This page says what I write
down, where it goes, and what I will and will not claim from it. It was
fixed on December 29, 2026, and changed on January 1, 2027, for several guests
instead of one and for the rule on AI assistants. Both were before anybody
was asked.

## What is kept

Each guest gets a folder, docs/guest-program/results/ and a name of their
choice, with these files.

- **program.s: the program as it was sent.** Not a character is changed. Its
  SHA-256 is in the result file. If it is repaired later, by the guest or by
  me, the repaired version is a second file with a line that says who
  changed what and why. The first one stays.
- **run.txt: every command line the guest gave and its output,** as the
  guest sent them, and beside them the output of each when I run it, and
  every other command I ran for the check.
- **form.md: the guest's form, word for word.** Time spent, what they
  opened, where the documents let them down, what they had to guess. Only
  the name is left out, if they asked for that.
- **questions.md: every question the guest asked me and every answer,** in
  order and with dates, copied from where they were asked. If I answered
  with something that is not in the documents, the answer says so.
- **result.md: my check,** described below.

I ask several people. So that no guest reads the program of another first, the
folders go into the repository together: on the day the last guest has sent
theirs or has told me that they stopped, and on January 12, 2027, at the
latest, with everything I have by then, whoever is still at work. A result that
comes later is added when it comes, until I submit. The message I asked with
goes in beside them.

## What the guest saw and what help they got

The result file states both, from the form and from my own record:

- whether I knew them before, and what I had told them about the chip.
  Somebody who had read its documents or had it explained to them is not a
  guest: what they send is published too, with that said, and not counted;
- whether they picked the protocol or I suggested it;
- whether they had seen anything of another guest's before they sent theirs;
- the tag they worked from, and that the folder docs/guest-program at that
  tag and the message I asked with are everything I gave them;
- which files they say they opened beyond the reading list, and above all
  whether they read the model, the tests or the Verilog to find something
  out;
- every answer of mine, as above;
- on a line of its own, "AI assistant: none" or "AI assistant: used", from
  their answer in the form, and if one was used, which one and what it did.
  Used for any part counts as used, also to explain a document. If the form
  does not say, I ask, and without an answer the line says "not stated";
- what other tools they used;
- what they knew before: the protocol, other chips of this kind.

I do not know what a guest did beyond what they tell me, and the result
file says that too.

## My check

I run the program on the tag the guest used, with the guest's commands and
with every run that the list asks for their protocol. Protocols 2 and 3 ask
for a second run without the pull-up: I make it if the guest did not. If
these runs do not show a line, because the list of levels was cut off or the
run was too short, I run again with options that change only how long the
run lasts and what is printed: --time, --all, --show, --window, --width,
--trace, --vcd. I never change the bytes of --push, a --cfg, --drive or
--loop, or the program.

Then I go through the lines under "Works" for their protocol in
[protocols.md](protocols.md), one by one: met, not met, or not shown by any
of the runs.

The lines marked (message) there say which parts and bits have to be on the
pin, and in what order. Such a line is met as a message when every part is
there, in order, and every bit has the right value when the signal is read
at the program's own speed: a bit counts as the kind whose time in the list
it is nearer to. The times in a message line are judged apart from that, by
the number, like every other line. So a message line can be met as a message
and not met as a time, and the result file says both.

Then three more things, each reported whatever comes out:

- the same run on the chip as it is when I submit it, if the chip has
  changed since the tag;
- the program on the Verilog, through the chip bench that compares every pad
  with the model on every clock, because the guest only had the model;
- a decoder that I did not write, where one exists for the protocol.

The result is one of five words, by these rules and not by how I feel about
it. The first row that applies is the result:

| Word | Means |
|---|---|
| not finished | the guest says they stopped before the program was done; the file says where and why, in their words |
| does not work | a message line is not met as a message |
| works in part | every message line that the runs show is met as a message, and a time or another line is not met; the file lists which |
| not shown | no line is found not met, but the runs cannot show one or more; the file says which and why |
| works | every line under "Works" is met, with the program as sent |

The word is for the program as sent, from the runs on the tag. What the
three further checks find is reported beside it and does not change it.

## What gets published

Everything above, for every guest who does not take it back, whatever the
result. If three people try and one program works, all three are in the
repository and in the write-up. The write-up also says when I asked and gives
three numbers: how many people I asked, how many said yes, and how many sent
something. If nobody sent anything, it says that.

A guest can take their name off, or their whole result back, until the day I
submit, January 18, 2027. A result that is taken back is still counted: the
write-up says that one guest withdrew, and nothing of what they sent or
found. I take its files out of the repository.

What a withdrawal cannot undo: an issue on GitHub is public from the moment
it is opened, and a result that was committed stays in the history of this
repository after its files are gone. A guest for whom that matters sends the
result by direct message and says so, and I wait for their word before I
commit it.

## What I will claim, and what not

A handful of people, most of whom I know, is not a measurement. The write-up
will say what happened: who, in a few words of background, wrote which program
in how many hours, with how many questions, with or without an AI assistant,
and where the documents failed them. It will not say that the documents are
sufficient, or that anybody can program the chip in an evening.

**With and without an AI assistant are counted apart.** I want at least three
guests who wrote without one, because what an AI model can do with documents
is a different question. Any sentence in the write-up about what people did
with this chip on their own counts only the results whose line says "AI
assistant: none", and gives their number and each one's word from the table
above, also the words that are not "works". The results with "used" and "not
stated" are given beside them, as what they are. If fewer than three wrote
without one, the write-up says how many there were and that I wanted three. I
cannot check what a guest answers, and the write-up says that too.

A document that I change because of a guest's finding is changed afterwards,
in a commit that names the finding. The guest's result stands against the
documents as they were.

## Before a person saw it

Claude wrote the request, the list of protocols, the form, this page and
mockingbird/run.py. Before any person was asked, two sessions of Claude that
had not been shown the chip tried the request from a fresh copy of the
repository, to find broken steps. The request and the command were repaired
from what they found. The documents of the chip were left as they were.

That was on the chip of December 29, which had 64 words of program for each
engine. The chip has changed since, and on January 1, 2027, Claude brought the
request and the command up to date with it. Nobody tried the new reading list
before the first guest. Claude ran the two programs of those sessions on the
new chip's model, and its own rough programs for the other three protocols:
all five give what the list asks for.

What those sessions tripped over in the documents is written down, with
their programs. I keep that file back until the guests are done, so that
nobody reads it first, and publish it with the results as
docs/guest-program/first-try.md. So that it can be seen then that it was not
changed in between, its SHA-256 is here:

    432e3b3286d4ce4b9b4d08e8493a07e6793d950520f9128e0752df6c4e977247

That trial is not a result. An AI model reading documents is not the
question here.

*Written by Claude; see docs/ai-use.md.*
