### 1. What gets collected

Every ordinary US Treasury note and bond auction since 2008, from two official sources. Fiscal
Data has the long history. TreasuryDirect adds the newest results. Where they overlap, the fresher
one is used. Daily yields come from the Treasury's own yield curve. Inflation-linked and
floating-rate securities are left out because their yields aren't comparable.

Before anything is saved, checks look for duplicates, impossible values, and buyer groups that
don't add up. If a check fails, the old results stay in place.

### 2. How demand is scored

Three measures are compared with the previous 12 auctions of the same maturity:

- **Bids per dollar sold** (bid-to-cover ratio). More is stronger.
- **Share left with dealers.** Dealers are expected to bid every time, so a big dealer share
  suggests other buyers stayed away.
- **Gap between the highest and median accepted yield.** A wide gap means the Treasury had to
  reach further to sell everything.

Each becomes a z-score: how many typical swings it is from its recent average. The score is their
average. At -1 or below an auction is called weak, and at +1 or above strong. Those cut-offs were
set before looking at any results.

Traders often use the "tail", the gap to the yield being traded just before the auction. That price
isn't free, so the highest-to-median gap stands in for it. It is related, but not the same.

### 3. How the effect on yields is tested

This is an event study. It compares how yields moved around weak auctions with how they moved
around all the others.

The ranges come from a **bootstrap**: the comparison is repeated thousands of times on reshuffled
history to see how much the answer wobbles. Whole months are reshuffled together, because auctions
in the same week react to the same news. If a range includes zero, the effect is unclear.

Then come the attempts to break the result: different years, cut-offs and maturities, and a
comparison with ordinary days that had a similar move. Several periods and checks are shown, so one
clear result on its own could be luck.

### 4. How the forecast works

Models predict the score of the next auction from what is known the evening before: recent scores,
the size on offer, and how yields have been moving.

- **Ridge regression** draws a straight-line relationship and holds back from extremes.
- **Random forest** averages many decision trees.
- **Gradient boosting** builds small trees one after another, each fixing earlier mistakes.

They are tested by **walking forward**: to predict 2020, a model only sees auctions before 2020.
The best one on 2014 to 2020 is then judged on 2021 onwards, which had no part in the choice.

Every model has to beat simple guesses: the average of past scores, always normal, and the same as
last time. If a model's range includes zero improvement, it hasn't clearly beaten the average.

### 5. What this can't tell you

- Daily yields can't separate what happened before the auction from what happened after it.
- The score is relative, so a slow decline over years becomes the new normal.
- Trading costs are ignored. This is research, not investment advice.
