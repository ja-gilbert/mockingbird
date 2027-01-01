# How the result of a guest program is recorded

A guest is somebody who had never seen this chip and wrote a program for it from
the documents ([the request](README.md)). This page says what I write down,
where it goes, and what I will and will not claim from it. It was fixed on
December 29, 2026, and changed on January 1, 2027: I now ask in public and not
one person, and results with and without an AI assistant are counted apart. Both
were before anybody was asked.

Later on January 1, after the first post, I made the request much shorter and
gave it a picture, because a reader had stopped at its rules. What I keep and
what I claim did not change. The request is now read on the main branch, and
everything it asks a guest to read is still at the tag. The longer one is there
too.

## What is kept

Each guest gets a folder, docs/guest-program/results/ and a name of their
choice, with these files.

- **program.s: the program as it was sent.** No instruction and no number is
  changed. Its SHA-256 is in the result file. If it is repaired later, by the
  guest or by me, the repaired version is a second file with a line that says
  who changed what and why. The first one stays.
- **run.txt: every command line the guest gave and its output,** as the
  guest sent them, and beside them the output of each when I run it, and
  every other command I ran for the check.
- **form.md: the guest's form, word for word.** Time spent, what they
  opened, where the documents let them down, what they had to guess.
- **questions.md: every question the guest asked me and every answer,** in
  order and with dates, copied from where they were asked. If I answered
  with something that is not in the documents, the answer says so.
- **result.md: my check,** described below.

From all of this I leave out four things only, and the place says that
something was left out: private data, insults, advertising, and the name of a
guest who asked for that or who never told me one to use.

Somebody who sends no program and no form, only the place where they were lost,
gets no folder and no word from the table below. What they wrote goes into one
list, docs/guest-program/results/places.md, in their words and with the date.

I ask in public, so several people may answer. So that no guest reads the
program of another here first, the folders go into the repository together, on
January 12, 2027, with everything I have by then, whoever is still at work. A
result that comes later is added when it comes. The text of every post goes in
beside them, with the place and the day, and my public answers under it. I do
not choose among the results: every one that has come by January 16, 2027, is
in.

## What the guest saw and what help they got

The result file states both, from the form and from my own record:

- whether I knew them before, and what I had told them about the chip.
  Somebody who had read its documents or had it explained to them is not a
  guest: what they send is published too, with that said, and not counted;
- where they found the request, and whether they picked the protocol or I
  suggested it;
- whether they had seen anything of another guest's before they sent theirs;
- the tag they worked from, and that the request, the folder
  docs/guest-program at that tag, the post they answered and my public answers
  up to the day they sent theirs are everything I gave them, apart from my
  answers to them;
- which files they say they, or an assistant of theirs, opened beyond the
  reading list, and above all whether the model, the tests or the Verilog were
  read to find something out;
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

Every program that has come by January 10, 2027, gets the whole check. One that
comes later gets as much of it as I have time for. Its result file says what was
done and what was not, and if the runs on the tag were not made, it says "not
checked" in place of the word.

I run the program on the tag the guest used, with the guest's commands, as far
as they are runs of mockingbird.run and nothing else, and with every run that
the list asks for their protocol. Protocols 2 and 3 ask for a second run without
the pull-up: I make it if the guest did not. If these runs do not show a line,
because the list of levels was cut off or the run was too short, I run again
with options that change only how long the run lasts and what is printed:
--time, --all, --show, --window, --width, --trace, --vcd. I never change the
bytes of --push, a --cfg, --drive or --loop, or the program.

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
repository and in the write-up. The write-up also says where and when I asked
and gives three numbers: how many people told me that they would try, how many
sent a program, finished or not, and how many sent only a place where they were
lost. If nobody sent anything, it says that.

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

A handful of people who chose to answer a post is not a measurement. The
write-up will say what happened: who, in a few words of background, wrote which
program in how many hours, with how many questions, with or without an AI
assistant, and where the documents failed them. It will not say that the
documents are sufficient, or that anybody can program the chip in an evening.

**With and without an AI assistant are counted apart.** A guest may use one.
What a person can do with the documents alone and what a person can do with an
assistant are two questions, so the write-up never gives one number for both.
It gives the number of results whose line says "AI assistant: none" and each
one's word from the table above, also the words that are not "works", and then
the same for "used" and for "not stated". Any sentence about what people did
with this chip on their own counts only the first kind. If there is none of
that kind, the write-up says so. I cannot check what a guest answers, and the
write-up says that too.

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

That trial is not a result. Claude started those sessions, and no person who
was new to the chip had a part in them. With a guest who uses an assistant
there is such a person, who at least picks the protocol and sends the result.
What else they did themselves, the form asks.

*Written by Claude; see docs/ai-use.md.*
