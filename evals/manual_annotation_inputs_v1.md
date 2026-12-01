# Manual AS-unit Annotation Inputs v1

These 15 versioned synthetic inputs are for independent human AS-unit annotation. They contain transcript text and synthetic, word-associated acoustic observations only. They contain no AS-unit boundaries, boundary suggestions, reference labels, or prompting examples. The three prompting examples belong in a separate artifact and are not part of this packet.

Acoustic observations are illustrative measurements from hypothetical 16 kHz mono recordings under the project settings. A pause is the detected silent interval after the named word and before the next word (or the end of the excerpt). Pitch is the median-F0 change in semitones across the comparison bands for the 300 ms before that word's end. `unknown` means unavailable or ambiguous. These observations are evidence only; no individual pause or pitch value dictates an AS-unit boundary. Transcripts preserve their spoken wording, including repetitions and repairs.

## Case 01

**Transcript**

I usually take the early bus because the road gets crowded after eight.

**Acoustic observations**

- `bus`: pause 120 ms; pitch change −0.6 semitones (flat)
- `because`: pause 40 ms; pitch unknown (overlapping voicing)
- `eight`: excerpt-final pause 680 ms; pitch change −2.4 semitones (falling)

## Case 02

**Transcript**

Maya opened the window and let the cold air come in.

**Acoustic observations**

- `window`: pause 70 ms; pitch change +0.3 semitones (flat)
- `and`: pause 20 ms; pitch unknown (insufficient voiced frames)
- `in`: excerpt-final pause 760 ms; pitch change −2.2 semitones (falling)

## Case 03

**Transcript**

When the lights went out, we waited by the door until someone found a flashlight.

**Acoustic observations**

- `out`: pause 540 ms; pitch change −2.5 semitones (falling)
- `door`: pause 90 ms; pitch change −0.4 semitones (flat)
- `flashlight`: excerpt-final pause 810 ms; pitch change −2.8 semitones (falling)

## Case 04

**Transcript**

I thought the package had arrived, but it was still at the post office.

**Acoustic observations**

- `arrived`: pause 610 ms; pitch change −2.3 semitones (falling)
- `but`: pause 80 ms; pitch change +0.5 semitones (flat)
- `office`: excerpt-final pause 720 ms; pitch change −2.1 semitones (falling)

## Case 05

**Transcript**

The blue one, the smaller one near the handle.

**Acoustic observations**

- `one` (after `blue`): pause 180 ms; pitch unknown (too few voiced frames)
- `one` (after `smaller`): pause 90 ms; pitch change −0.2 semitones (flat)
- `handle`: excerpt-final pause 650 ms; pitch change −2.6 semitones (falling)

## Case 06

**Transcript**

We can call them tomorrow, or I can send the forms this afternoon.

**Acoustic observations**

- `tomorrow`: pause 570 ms; pitch change +2.2 semitones (rising)
- `or`: pause 60 ms; pitch unknown (ambiguous word alignment)
- `afternoon`: excerpt-final pause 790 ms; pitch change −2.4 semitones (falling)

## Case 07

**Transcript**

He picked up the keys, checked the front door, and walked back to the car.

**Acoustic observations**

- `keys`: pause 130 ms; pitch change −0.5 semitones (flat)
- `door`: pause 110 ms; pitch change −0.7 semitones (flat)
- `and`: pause 30 ms; pitch unknown (insufficient voiced frames)
- `car`: excerpt-final pause 700 ms; pitch change −2.2 semitones (falling)

## Case 08

**Transcript**

I was going to ask Lena, well, I did ask her, but she hasn't checked her messages.

**Acoustic observations**

- `Lena`: pause 260 ms; pitch change +0.4 semitones (flat)
- `well`: pause 190 ms; pitch change −0.3 semitones (flat)
- `her`: pause 560 ms; pitch change −2.1 semitones (falling)
- `messages`: excerpt-final pause 740 ms; pitch change −2.7 semitones (falling)

## Case 09

**Transcript**

If you leave the soup on low, it should stay warm while we set the table.

**Acoustic observations**

- `low`: pause 490 ms; pitch change +1.8 semitones (flat)
- `warm`: pause 100 ms; pitch change −0.2 semitones (flat)
- `table`: excerpt-final pause 680 ms; pitch change −2.3 semitones (falling)

## Case 10

**Transcript**

No, the Tuesday meeting, not the one they moved to Thursday.

**Acoustic observations**

- `No`: pause 210 ms; pitch change +2.4 semitones (rising)
- `meeting`: pause 160 ms; pitch change −0.6 semitones (flat)
- `Thursday`: excerpt-final pause 620 ms; pitch change −2.0 semitones (falling)

## Case 11

**Transcript**

I asked whether the library was open, and the guard said it closed an hour ago.

**Acoustic observations**

- `open`: pause 130 ms; pitch change +0.2 semitones (flat)
- `and`: pause 80 ms; pitch unknown (ambiguous alignment)
- `said`: pause 50 ms; pitch change −0.4 semitones (flat)
- `ago`: excerpt-final pause 810 ms; pitch change −2.5 semitones (falling)

## Case 12

**Transcript**

There were three, no, four chairs beside the stage, and none of them matched.

**Acoustic observations**

- `three`: pause 170 ms; pitch change +0.1 semitones (flat)
- `no`: pause 100 ms; pitch change +1.1 semitones (flat)
- `stage`: pause 590 ms; pitch change −2.2 semitones (falling)
- `and`: pause 70 ms; pitch unknown (insufficient voiced frames)
- `matched`: excerpt-final pause 760 ms; pitch change −2.6 semitones (falling)

## Case 13

**Transcript**

Although the recipe looked complicated, the first step was just mixing the flour and water.

**Acoustic observations**

- `complicated`: pause 520 ms; pitch change −2.1 semitones (falling)
- `step`: pause 100 ms; pitch change −0.3 semitones (flat)
- `water`: excerpt-final pause 700 ms; pitch change −2.4 semitones (falling)

## Case 14

**Transcript**

You put the receipt in the drawer, right, so we can return the lamp if it flickers.

**Acoustic observations**

- `drawer`: pause 180 ms; pitch change −0.4 semitones (flat)
- `right`: pause 300 ms; pitch change +2.1 semitones (rising)
- `so`: pause 90 ms; pitch unknown (ambiguous word alignment)
- `flickers`: excerpt-final pause 730 ms; pitch change −2.2 semitones (falling)

## Case 15

**Transcript**

The train was delayed again, so we got coffee while we waited, and then the platform changed.

**Acoustic observations**

- `again`: pause 560 ms; pitch change −2.3 semitones (falling)
- `coffee`: pause 80 ms; pitch change +0.3 semitones (flat)
- `waited`: pause 140 ms; pitch unknown (no reliable voiced frame pair)
- `then`: pause 60 ms; pitch change +0.1 semitones (flat)
- `changed`: excerpt-final pause 820 ms; pitch change −2.5 semitones (falling)
