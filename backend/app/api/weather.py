import logging
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field

from app.models.user import User
from app.services import day_weather
from app.services.plan_service import PLAN_DAYS_AHEAD
from app.services.weather_service import GeocodingServiceError, WeatherService, WeatherServiceError
from app.utils.auth import get_current_user
from app.utils.errors import CodedHTTPException
from app.utils.timezone import get_user_today

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/weather", tags=["Weather"])

GEOCODING_FAILURE_DETAIL = "Unable to geocode saved location name. Please try again later or update your location in settings."


class WeatherResponse(BaseModel):
    temperature: float = Field(description="Temperature in Celsius")
    feels_like: float = Field(description="Apparent temperature in Celsius")
    humidity: int = Field(description="Relative humidity percentage")
    precipitation_chance: int = Field(description="Chance of precipitation percentage")
    precipitation_mm: float = Field(description="Current precipitation in mm")
    wind_speed: float = Field(description="Wind speed in km/h")
    condition: str = Field(description="Weather condition description")
    condition_code: int = Field(description="WMO weather code")
    is_day: bool = Field(description="Whether it's daytime")
    uv_index: float = Field(description="UV index")
    timestamp: str = Field(description="Timestamp of weather data")
    temp_min: float | None = None
    temp_max: float | None = None


class ForecastDayResponse(BaseModel):
    date: str = Field(description="Date in YYYY-MM-DD format")
    temp_min: float = Field(description="Minimum temperature in Celsius")
    temp_max: float = Field(description="Maximum temperature in Celsius")
    precipitation_chance: int = Field(description="Maximum precipitation chance percentage")
    condition: str = Field(description="Weather condition description")
    condition_code: int = Field(description="WMO weather code")


class ForecastResponse(BaseModel):
    latitude: float
    longitude: float
    forecast: list[ForecastDayResponse]


class WeatherOverride(BaseModel):
    temperature: float = Field(description="Temperature in Celsius")
    condition: str = Field(default="unknown", description="Weather condition")
    precipitation_chance: int = Field(default=0, ge=0, le=100)


@router.get("/current", response_model=WeatherResponse)
async def get_current_weather(
    current_user: Annotated[User, Depends(get_current_user)],
    latitude: float | None = Query(None, ge=-90, le=90),
    longitude: float | None = Query(None, ge=-180, le=180),
) -> WeatherResponse:
    weather_service = WeatherService()
    lat = latitude if latitude is not None else current_user.location_lat
    lon = longitude if longitude is not None else current_user.location_lon

    if (lat is None and lon is None) and current_user.location_name:
        try:
            geocoded = await weather_service.geocode_location_name(current_user.location_name)
        except GeocodingServiceError as e:
            logger.error(f"Geocoding service error: {e}")
            raise CodedHTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "LOCATION_UNRESOLVED",
                GEOCODING_FAILURE_DETAIL,
            ) from None
        if geocoded:
            lat, lon, _ = geocoded

    if lat is None or lon is None:
        raise CodedHTTPException(
            status.HTTP_400_BAD_REQUEST,
            "LOCATION_NOT_SET",
            "Location not set. Please provide coordinates or set your location in settings.",
        )

    try:
        weather = await weather_service.get_current_weather(float(lat), float(lon))
    except WeatherServiceError as e:
        logger.error(f"Weather service error: {e}")
        raise CodedHTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "WEATHER_UNAVAILABLE",
            "Weather service temporarily unavailable",
        ) from None

    return WeatherResponse(
        temperature=weather.temperature,
        feels_like=weather.feels_like,
        humidity=weather.humidity,
        precipitation_chance=weather.precipitation_chance,
        precipitation_mm=weather.precipitation_mm,
        wind_speed=weather.wind_speed,
        condition=weather.condition,
        condition_code=weather.condition_code,
        is_day=weather.is_day,
        uv_index=weather.uv_index,
        timestamp=weather.timestamp.isoformat(),
        temp_min=weather.temp_min,
        temp_max=weather.temp_max,
    )


@router.get("/forecast", response_model=ForecastResponse)
async def get_weather_forecast(
    current_user: Annotated[User, Depends(get_current_user)],
    latitude: float | None = Query(None, ge=-90, le=90),
    longitude: float | None = Query(None, ge=-180, le=180),
    days: int = Query(7, ge=1, le=16),
) -> ForecastResponse:
    weather_service = WeatherService()
    lat = latitude if latitude is not None else current_user.location_lat
    lon = longitude if longitude is not None else current_user.location_lon

    if (lat is None and lon is None) and current_user.location_name:
        try:
            geocoded = await weather_service.geocode_location_name(current_user.location_name)
        except GeocodingServiceError as e:
            logger.error(f"Geocoding service error: {e}")
            raise CodedHTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "LOCATION_UNRESOLVED",
                GEOCODING_FAILURE_DETAIL,
            ) from None
        if geocoded:
            lat, lon, _ = geocoded

    if lat is None or lon is None:
        raise CodedHTTPException(
            status.HTTP_400_BAD_REQUEST,
            "LOCATION_NOT_SET",
            "Location not set. Please provide coordinates or set your location in settings.",
        )

    try:
        forecast = await weather_service.get_daily_forecast(float(lat), float(lon), days)
    except WeatherServiceError as e:
        logger.error(f"Weather service error: {e}")
        raise CodedHTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "WEATHER_UNAVAILABLE",
            "Weather service temporarily unavailable",
        ) from None

    return ForecastResponse(
        latitude=float(lat),
        longitude=float(lon),
        forecast=[
            ForecastDayResponse(
                date=day.date,
                temp_min=day.temp_min,
                temp_max=day.temp_max,
                precipitation_chance=day.precipitation_chance,
                condition=day.condition,
                condition_code=day.condition_code,
            )
            for day in forecast
        ],
    )


class DayWeatherResponse(BaseModel):
    date: str = Field(description="Date in YYYY-MM-DD format")
    temp_min: float
    temp_max: float
    precipitation_chance: int
    condition: str
    condition_code: int
    source: str = Field(description='"forecast" (up to 7 days ahead) or "history" (usual weather)')
    umbrella: bool = Field(description="Rain is likely: take an umbrella")


async def _user_location(user: User) -> tuple[float, float]:
    lat, lon = user.location_lat, user.location_lon
    if (lat is None and lon is None) and user.location_name:
        try:
            geocoded = await WeatherService().geocode_location_name(user.location_name)
        except GeocodingServiceError as e:
            logger.error(f"Geocoding service error: {e}")
            raise CodedHTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "LOCATION_UNRESOLVED",
                GEOCODING_FAILURE_DETAIL,
            ) from None
        if geocoded:
            lat, lon, _ = geocoded
    if lat is None or lon is None:
        raise CodedHTTPException(
            status.HTTP_400_BAD_REQUEST,
            "LOCATION_NOT_SET",
            "Location not set. Please provide coordinates or set your location in settings.",
        )
    return float(lat), float(lon)


@router.get("/day/{day}", response_model=DayWeatherResponse | None)
async def get_weather_for_day(
    day: date,
    current_user: Annotated[User, Depends(get_current_user)],
) -> DayWeatherResponse | None:
    """Weather of a day from today on: live forecast up to 7 days ahead, usual weather later."""
    today = get_user_today(current_user)
    if (day - today).days < 0 or (day - today).days > PLAN_DAYS_AHEAD:
        return None
    lat, lon = await _user_location(current_user)
    try:
        weather = await day_weather.get_day_weather(lat, lon, day, today)
    except (WeatherServiceError, ValueError) as e:
        logger.error(f"Weather service error: {e}")
        raise CodedHTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "WEATHER_UNAVAILABLE",
            "Weather service temporarily unavailable",
        ) from None
    if weather is None:
        return None
    return DayWeatherResponse(
        date=weather.date,
        temp_min=weather.temp_min,
        temp_max=weather.temp_max,
        precipitation_chance=weather.precipitation_chance,
        condition=weather.condition,
        condition_code=weather.condition_code,
        source=weather.source,
        umbrella=weather.umbrella,
    )
