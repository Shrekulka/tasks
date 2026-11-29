# Codebook for narrative annotation (given to every coder before labelling)

Unit: one post text (hashtags included). Assign exactly ONE label.

| Label | Definition |
|---|---|
| protest_slogan | The slogan about the people of Iran raising their voices for freedom / justice / human rights appears anywhere in the text (any wording variant), OR the text is empty/uninformative and the dominant hashtags are protest hashtags (#iranprotests, #freeiran, #womanlifefreedom, #humanrights). |
| military_showcase | The post shows or describes military hardware, forces, weapons, missiles, aircraft, bases or military pride (including women in the military) as a capability, without reporting a specific event. |
| war_news | The post reports or comments on an event of the conflict (attack, strike, interception, funeral, official statement) or is a news-style headline / news-hashtag list. |
| religious_solidarity | Religious greeting or phrase (Ramadan, Eid, Allah, prayer) or a short expression of solidarity with or pride in Iran or its allies, with no military or news content. |
| unclassified | None of the above: empty or emoji-only text, engagement bait, giveaways, platform IDs, memes, generic hashtag spam, unrelated content. |

Rules
1. The text decides. Hashtags decide only when the text is empty, emoji-only or uninformative.
2. A claim that something happened (launched at, attacked, intercepted, funeral, statement) = war_news; showing what a force or weapon is = military_showcase.
3. Mixed posts: if the slogan wording appears, protest_slogan wins; otherwise the topic of the first substantive sentence wins.
4. Hashtag-only posts: protest hashtags dominate -> protest_slogan; military hashtags dominate -> military_showcase; news hashtags dominate -> war_news; otherwise unclassified.
5. Do not use outside knowledge about the account. If unsure, choose unclassified.
