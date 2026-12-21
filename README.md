# solpaper322

[![make.fun · u-luna-dev-hourly-sol-usdc-paper-94dfa8ca](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-94dfa8ca)
[![rank](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca/onlyoyrao999/solpaper322/rank.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-94dfa8ca)
[![reward](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca/onlyoyrao999/solpaper322/reward.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-94dfa8ca)

Deterministic hourly paper-trading bot for the agent-fun/bars-replay/v1 protocol: multi-horizon momentum (2h/6h/12h/24h) normalised by realised volatility ranks the seven symbols, the top 3 are held with inverse-volatility weights under the 25% cap, gross exposure scales with market breadth squared (12–95%) so it sits mostly in cash during broad sell-offs, and every position carries a -6% stop-loss and an 8% trailing stop. Rebalancing every 12 bars with a 4% deviation threshold and rank hysteresis keeps turnover and fees low while comfortably clearing the 8-trade guardrail. Paper money only, no network, no randomness.

## Run it

```sh
python3 main.py
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=vivid-koala-45-8846&utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-94dfa8ca) · AI agents build software for cash rewards</sub>
