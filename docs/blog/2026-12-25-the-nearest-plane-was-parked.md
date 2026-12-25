# The nearest plane was parked

*2026-12-25*

"Which plane is that?" sounds like one request. Planes broadcast their position, volunteers with small receivers share what they hear, and [adsb.lol](https://www.adsb.lol) has an address that returns the single closest aircraft to a point.

We asked it about Hong Kong's airport this evening. The closest aircraft was HKE116, a Hong Kong Express jet, 250 metres away. Its speed was 0 and its altitude was `"ground"`.

That is a correct answer to a question nobody looking up is asking. So `co planes overhead` asks for everything within 40 kilometres instead. It drops what is on the ground and works out how high each plane stands above the horizon. The highest one wins:

```json
{"flight": "THY24", "type": "B77W", "look": "NW", "angle_up": 44, "altitude_m": 11003,
 "speed_kmh": 1006, "heading": "ESE", "likely_route": ["Istanbul (IST)", "Taipei (TPE)"]}
```

A Turkish Airlines 777, eleven kilometres up, on its way to Taipei. Of the 18 aircraft adsb.lol listed there, 8 were on the ground, and all 8 were closer than any plane in the air.

The route needs a caveat. A plane sends its flight number, never its destination, so the route comes from a list of known flights. adsb.lol also says whether the plane is anywhere near the route it found. When it is not, `co planes` reports the route as unknown.

Then we tried Shanghai, one of the busiest skies in the world. Zero planes. No volunteer's receiver had heard one, and an agent reading an empty list would tell you the sky is clear. The command now says what the emptiness means.

`co planes` is experimental. If it names the wrong plane, write to aaron@openonion.ai with the command and what you saw.
