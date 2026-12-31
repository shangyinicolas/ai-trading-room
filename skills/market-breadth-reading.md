# Reading market breadth

Market breadth measures how many stocks take part in a move. The score runs from
0 to 100; 100 is the healthiest. Zones (adapted from tradermonty's
market-breadth-analyzer, MIT licensed):

- 80 to 100 strong: broad participation.
- 60 to 79 healthy: normal conditions.
- 40 to 59 neutral: be selective.
- 20 to 39 weakening: smaller positions and taking profit for symbols that move with
  the market.
- 0 to 19 critical: hold cash for symbols that move with the market.

How the portfolio manager uses it:
- Breadth may only make a decision more conservative, never less.
- Weak breadth is about the market, not about every stock. Cut for a symbol that just
  follows the market: an index or sector ETF, or a stock with no news of its own and a
  relative strength near or below zero against SPY. Do not cut for a leader: 20-day
  relative strength of about +5 points or more AND its own catalyst (earnings beat, a
  major order, an upgrade). Its position is already bounded by the 1.5%-risk sizing, so
  breadth leaves it at that starter size (at half of it when breadth is under 20).
- Say in the rationale which case it is: "follows the market" or "leader with its own
  catalyst". A bare "breadth is weak" is not a reason.
- A strong score never justifies exceeding position caps or cash floors.
- Data older than 5 days or missing means "no breadth information"; do not guess.
- The score is from the previous close; it is a daily signal, not an intraday one.
