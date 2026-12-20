# Tutorial: Create a Slack Slash Command Bot with Python

This tutorial walks through building a Python Slack slash-command bot locally with `slash-slacker`, connecting it to a Slack workspace, and deploying it in a container.

The runnable example application referenced below is included in the repository under [`docs/examples/app/`](https://github.com/psaintelligence/slash-slacker/tree/main/docs/examples/app), alongside a minimal single-file example at [`docs/examples/example.py`](https://github.com/psaintelligence/slash-slacker/blob/main/docs/examples/example.py).

## Overview of the `slash-slacker` Framework

When a Slack slash command is executed, Slack sends a `POST` request with the command text, channel, user, and callback `response_url` as form-encoded data.

`slash-slacker` listens for, validates, parses, routes, and responds to Slack slash-command requests — and automatically generates help dialogs from your command definitions. It also bundles `mock-slack` for sending mock Slack payloads during local development.

## 1. Echo Command

Create a new project directory containing `main.py`, then install the PSA Intelligence fork of `slash-slacker` (`>=0.3.0`):

```bash
pip install "slash-slacker @ git+https://github.com/psaintelligence/slash-slacker.git@main"
```

Every `slash-slacker` app needs two lines: instantiating `SlashSlacker` and exposing the underlying `FastAPI` app for your ASGI server (e.g., `uvicorn`). For local development, pass `dev=True` to disable Slack request signature verification:

```python
from slash_slacker import SlashSlacker

slash = SlashSlacker(dev=True)
app = slash.get_fast_api()
```

Now add an `echo` command with `--upper` and `--lower` flags. When a command has only one non-flag `str` parameter, `slash-slacker` passes the entire remaining command text to that parameter instead of splitting on whitespace:

```python
from slash_slacker import Flag, SlashSlacker

slash = SlashSlacker(dev=True)
app = slash.get_fast_api()


@slash.command("echo")
def echo(content: str, upper=Flag(), lower=Flag()):
    if upper:
        return content.upper()
    if lower:
        return content.lower()
    return content
```

Install `uvicorn` (`pip install uvicorn`) and start the server on port `9002`:

```bash
uvicorn main:app --port 9002 --reload
```

You should see:

```text
INFO:     Uvicorn running on http://127.0.0.1:9002 (Press CTRL+C to quit)
INFO:     Started reloader process [45640] using StatReload
INFO:     Started server process [45642]
INFO:     Waiting for application startup.
INFO:     Application startup complete.
```

In a second terminal, run `mock-slack`. At the `MSG: ` prompt, enter `echo hello world --upper` (without a leading `/slash_command`). `mock-slack` posts the payload to your local server and opens the Block Kit response in the Slack Block Kit Builder:

![Slack Block Kit Builder - echo upper](assets/img/tutorial/hello_world_echo_upper.png)

## 2. Aggregate Command (`Enum` & `UnknownLengthList`)

Next, implement `agg {function} num1 num2 ...` using `Enum` (validates against a fixed set of values) and `UnknownLengthList` (parses the remaining whitespace-delimited arguments into a typed list):

```python
from slash_slacker import Enum, Flag, Float, SlashSlacker, UnknownLengthList

slash = SlashSlacker(dev=True)
app = slash.get_fast_api()


@slash.command("agg")
def agg(
    fn: str = Enum(values={"avg", "sum", "count"}),
    nums: list[float] = UnknownLengthList(arg_type=Float()),
    r: bool = Flag(),
):
    if fn == "avg":
        v = sum(nums) / len(nums)
    elif fn == "sum":
        v = sum(nums)
    else:
        v = len(nums)

    if r:
        return round(v)
    return v
```

Test it in `mock-slack` with `agg sum 1 2 3 4`:

![Slack Block Kit Builder - agg sum](assets/img/tutorial/agg_sum_1_2_3_4.png)

## 3. Auto-Generated Help Dialog

Request global help with `help`, `--help`, or a bare slash command (no text):

![Slack Block Kit Builder - global help bare](assets/img/tutorial/global_help_bare.png)

Request command-specific help with `echo --help` or `agg --help`:

![Slack Block Kit Builder - echo help bare](assets/img/tutorial/echo_help_bare.png)

![Slack Block Kit Builder - agg help bare](assets/img/tutorial/agg_help_bare.png)

Add `description`, `summary`, and `help` metadata to enrich the generated dialogs:

```python
from slash_slacker import Enum, Flag, Float, SlashSlacker, String, UnknownLengthList

slash = SlashSlacker(dev=True, description="An example Slack slash command server.")
app = slash.get_fast_api()


@slash.command(
    "echo",
    summary="Echoes the input.",
    help="Echoes the input, modifying the content if specified.",
)
def echo(
    content: str = String(help="The content to be echoed."),
    upper=Flag(help="The response should be made UPPER CASE"),
    lower=Flag(help="The response should be made lower case"),
):
    if upper:
        return content.upper()
    if lower:
        return content.lower()
    return content


@slash.command(
    "agg",
    summary="Aggregates given values.",
    help="Aggregates the given values according to the specified aggregate function.",
)
def agg(
    fn: str = Enum(values={"avg", "sum", "count"}, help="The aggregate function to be used."),
    nums: list[float] = UnknownLengthList(arg_type=Float(), help="The numbers to be aggregated."),
    r: bool = Flag(help="Round the response to the nearest whole number."),
):
    if fn == "avg":
        v = sum(nums) / len(nums)
    elif fn == "sum":
        v = sum(nums)
    else:
        v = len(nums)

    if r:
        return round(v)
    return v
```

Request the help dialogs again to see the added metadata:

![Slack Block Kit Builder - global help](assets/img/tutorial/global_help.png)

![Slack Block Kit Builder - echo help](assets/img/tutorial/echo_help.png)

![Slack Block Kit Builder - agg help](assets/img/tutorial/agg_help.png)

## 4. Weather Forecast (Calling External APIs)

To fetch external data, let's build a `forecast` command that takes a location such as `boston mass` and returns a 7-day forecast using [`geocode.xyz`](https://geocode.xyz/api) for geocoding and [`open-meteo.com`](https://open-meteo.com/en/docs) for weather data.

First, inspect the APIs with `curl` and `jq`:

```bash
curl 'https://geocode.xyz/boston%20mass?json=1' | jq
```

```json
{
  "standard": {
    "addresst": {},
    "statename": {},
    "city": "Boston",
    "prov": "US",
    "countryname": "United States of America",
    "postal": {},
    "confidence": "0.266666666666667"
  },
  "longt": "-71.08913",
  "alt": {},
  "elevation": {},
  "latt": "42.32050"
}
```

```bash
curl 'https://api.open-meteo.com/v1/forecast?latitude=42.32050&longitude=-71.08913&timezone=auto&daily=temperature_2m_max&daily=precipitation_probability_mean' | jq
```

```json
{
  "latitude": 42.31353,
  "longitude": -71.08243,
  "generationtime_ms": 3.103017807006836,
  "utc_offset_seconds": -18000,
  "timezone": "America/New_York",
  "timezone_abbreviation": "EST",
  "elevation": 31,
  "daily_units": {
    "time": "iso8601",
    "temperature_2m_max": "°C",
    "precipitation_probability_mean": "%"
  },
  "daily": {
    "time": ["2023-03-05", "2023-03-06", "2023-03-07"],
    "temperature_2m_max": [5.4, 5, 2.2],
    "precipitation_probability_mean": [2, 0, 6]
  }
}
```

Now wire the geocoding, forecast lookup, and formatting into a command handler:

```python
from urllib.parse import quote

import requests


def get_location(location: str):
    raw_location_data = requests.get(f"https://geocode.xyz/{quote(location)}?json=1", timeout=10)
    if not raw_location_data.ok:
        return None, None, None, "There was an issue with `geocode.xyz`. Please try again."
    location_data = raw_location_data.json()
    if "error" in location_data:
        return None, None, None, "There was a problem identifying the provided location."
    refined_location = f"{location_data['standard']['city']} | {location_data['standard']['countryname']}"
    return location_data["latt"], location_data["longt"], refined_location, None


def get_forecast(latitude: float, longitude: float):
    raw_weather_data = requests.get(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": latitude,
            "longitude": longitude,
            "timezone": "auto",
            "daily": [
                "temperature_2m_max",
                "temperature_2m_min",
                "apparent_temperature_max",
                "apparent_temperature_min",
                "sunrise",
                "sunset",
                "rain_sum",
                "showers_sum",
                "snowfall_sum",
                "precipitation_probability_mean",
            ],
        },
        timeout=10,
    )
    if not raw_weather_data.ok:
        return None, "There was an issue with `open-meteo.com`. Please try again."
    return raw_weather_data.json()["daily"], None


def _generate_day_forecast(
    date: str,
    temp_min: float,
    temp_max: float,
    real_feel_min: float,
    real_feel_max: float,
    sunrise: str,
    sunset: str,
    rain: float,
    shower: float,
    snowfall: float,
    precipitation_probability: float,
):
    sunrise_time = sunrise.split("T")[-1]
    sunset_time = sunset.split("T")[-1]
    return f"""
> *{date}*
> :sunrise: {sunrise_time} :city_sunset: {sunset_time}
> Temp/Real-feel :arrow_up_small: {round(temp_max)}/{round(real_feel_max)}C :arrow_down_small: {round(temp_min)}/{round(real_feel_min)}C
> Precipitation: {round(precipitation_probability)}% | :rain_cloud: {round(rain + shower, 2)}mm :snow_cloud: {round(snowfall, 1)}cm
    """.strip()


@slash.command("forecast")
def forecast(location: str):
    latitude, longitude, location_description, err = get_location(location)
    if err is not None or latitude is None or longitude is None:
        return err
    daily, err = get_forecast(latitude, longitude)
    if err is not None or daily is None:
        return err

    forecast_blocks = [
        _generate_day_forecast(
            date,
            daily["temperature_2m_min"][index],
            daily["temperature_2m_max"][index],
            daily["apparent_temperature_min"][index],
            daily["apparent_temperature_max"][index],
            daily["sunrise"][index],
            daily["sunset"][index],
            daily["rain_sum"][index],
            daily["showers_sum"][index],
            daily["snowfall_sum"][index],
            daily["precipitation_probability_mean"][index],
        )
        for index, date in enumerate(daily["time"])
    ]

    joined_blocks = "\n\n".join(forecast_blocks)
    return f"""
*7 day forecast for {location_description}*
{joined_blocks}
    """.strip()
```

Test it with `mock-slack` using `forecast boston mass`:

![Boston Mass Forecast](assets/img/tutorial/forecast_boston_mass.png)

Before deploying, remove `dev=True` and supply your Slack signing secret:

```python
import os

slash = SlashSlacker(
    signing_secret=os.environ["SLACK_SIGNING_SECRET"],
    description="An example Slack slash command server.",
)
```

## 5. Deployment & Slack Integration

There are five high-level steps to deploy and wire up the bot:

1. Build a deployment container (see sample files in [`docs/examples/app/`](https://github.com/psaintelligence/slash-slacker/tree/main/docs/examples/app)).
2. Create a Slack App.
3. Deploy the container to your hosting provider (the original walkthrough used Heroku).
4. Register the slash command in the Slack App pointing at `/slash_slacker`.
5. Install the Slack App in your workspace.

### Build the Container

Test the sample container locally:

```bash
docker build docs/examples/app -t slash-slacker:latest
docker run --env PORT=9002 slash-slacker:latest
```

### Create the Slack App

1. Navigate to the [Slack Apps page](https://api.slack.com/apps/) and click **Create New App**.
2. Choose **From Scratch**.
3. Give the app a name and pick your workspace.

On the **Basic Information** page, reveal and copy the **Signing Secret** under **App Credentials**:

![Slack Basic Information](assets/img/tutorial/basic_app_info.png)

### Deploy & Configure the Request URL

Deploy the container with `SLACK_SIGNING_SECRET` set in its environment (e.g., Heroku, Cloud Run, Fly.io, or your own container host). For example, on Heroku:

```bash
heroku login
heroku container:login
heroku container:push web -a heroku-app-name
heroku container:release web -a heroku-app-name
heroku domains -a heroku-app-name
```

Back in your Slack App settings, open **Slash Commands** → **Create New Command**:

- **Command:** `/slash-slacker`
- **Request URL:** `https://<your-host>/slash_slacker`
- **Usage Hint:** `help`

Save the command, then open **Install App** → **Install to Workspace** and authorize it. You can now invoke `/slash-slacker forecast boston mass` from any channel or DM.
