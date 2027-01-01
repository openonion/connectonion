# co satellite

Find and fetch a free satellite picture of a place: Sentinel-2 since 2015, and Landsat back to 1982.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co satellite search --lat -33.857 --lon 151.215 --since 2026-06 --clouds 20   # what there is, newest first
co satellite search --lat 40.42 --lon -3.70 --since 1986 --until 1986         # the same place, forty years ago
co satellite get <picture ID> --lat -33.857 --lon 151.215 --km 5 --output harbour.png
```

No account and no key. A place name in place of `--lat` and `--lon` works too, and is looked up with `co maps`, which needs a Google key.

`search` prints the ID, the time (UTC), the satellite, how many metres one pixel covers, and the clouds. `get` cuts out a square around the place, north up, and writes a new PNG or JPEG. It reads only the parts of the scene that it needs.

## Is it sharp enough?

| Satellite | One pixel | Good for | Since |
|---|---|---|---|
| Sentinel-2 | 10 metres | a harbour, a fire, a field, a large building as a few dots | 2015 |
| Landsat | 30 metres | a city growing, a lake drying | 1982 |

For cars, roofs or one house, a sharper picture costs money. This command does not sell or order any.

## Clouds and dates

- `clouds_percent` is for the whole scene, 110 kilometres across or more. The place can be clear in a cloudy scene, and covered in a clear one. Look at the picture before you say what it shows.
- A place gets a new Sentinel-2 picture every few days. Nothing here is live, so always give the date with the picture.
- One day can have several IDs, because scenes overlap. When one does not reach the place, `get` says so. Black areas lie outside the scene.
- `--km` goes up to 100. Above 15 kilometres of Sentinel-2 the picture gets coarser, and `metres_per_pixel` says how much.

## Using the picture

`get` prints the credit line that the owner asks for. Both archives are free to reuse. Keep the credit with the picture: [Copernicus Sentinel data](https://sentinel.esa.int/documents/247904/690755/Sentinel_Data_Legal_Notice), [Landsat](https://usgs.gov/faqs/are-there-any-restrictions-use-or-redistribution-landsat-data).

Landsat stores amounts of light instead of a finished picture. `co` turns them into colours the same way every time, so two years can be compared by eye. They are not measurements.

## Where it comes from

Microsoft's [Planetary Computer](https://planetarycomputer.microsoft.com/) keeps both archives in an open catalogue (STAC). It gives no promise that the service stays up. Your coordinates go there, and nothing else.

Sources: [STAC](https://stacspec.org/), [Cloud Optimized GeoTIFF](https://docs.ogc.org/is/21-026/21-026.html), [Microsoft's own client](https://github.com/microsoft/planetary-computer-sdk-for-python). Issue [#4299](https://github.com/openonion/connectonion/issues/4299).
