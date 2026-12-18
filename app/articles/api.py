from typing import Union

import requests
from flask import abort, current_app, json
from werkzeug.exceptions import Forbidden, NotFound

from app.articles import (
    GC_ARTICLES_AUTH_API_ENDPOINT,
    GC_ARTICLES_AUTH_TOKEN_CACHE_KEY,
    GC_ARTICLES_AUTH_TOKEN_CACHE_TTL,
    GC_ARTICLES_FALLBACK_CACHE_PREFIX,
    GC_ARTICLES_FALLBACK_CACHE_TTL,
    REQUEST_TIMEOUT,
    get_current_locale,
)
from app.extensions import redis_client


def get_content(endpoint: str, params={}, auth_required=False, cacheable=True) -> Union[dict, None]:
    base_url = current_app.config["GC_ARTICLES_API"]
    cache_key = _get_cache_key(endpoint, params)
    headers = _get_headers(auth_required=auth_required)

    try:
        url = f"https://{base_url}/wp-json/{endpoint}"
        response = requests.get(url, params=params, headers=headers, timeout=REQUEST_TIMEOUT)
        parsed = json.loads(response.content.decode("utf-8"))

        if response.status_code == 403:
            raise Forbidden()

        if response.status_code >= 400 or not parsed:
            """Getting back a 4xx or 5xx status code"""
            current_app.logger.info(
                "Error requesting content. URL: {request_url}, params: {request_params}, "
                "status: {response_status}, data: {response_data}",
                extra={
                    "request_url": url,
                    "request_params": params,
                    "response_status": response.status_code,
                    "response_data": parsed,
                },
            )
            raise NotFound()

        """Long-term "Fallback" cache"""
        if cacheable:
            current_app.logger.info(f"Saving to cache: {cache_key}")
            redis_client.set(cache_key, json.dumps(parsed), ex=GC_ARTICLES_FALLBACK_CACHE_TTL)

        return parsed
    except Forbidden:
        abort(403)
    except requests.exceptions.ConnectionError:
        """Fallback cache in case we can't connect to GC Articles"""
        cached = redis_client.get(cache_key)
        if cached is not None:
            current_app.logger.info(f"Cache hit: {cache_key}")
            obj = json.loads(cached)
            if isinstance(obj, list):
                return obj[0]
            return obj

        current_app.logger.info(f"Cache miss: {cache_key}")
        return None
    except Exception as err:
        current_app.logger.info(err)
        return None


def _get_cache_key(endpoint, params):
    cache_key = f"{GC_ARTICLES_FALLBACK_CACHE_PREFIX}{endpoint}"
    lang = get_current_locale(current_app)
    slug = params.get("slug")
    if slug:
        cache_key += f"/{lang}/{slug}"
    return cache_key


def validate_token(token):
    auth_endpoint = GC_ARTICLES_AUTH_API_ENDPOINT
    base_endpoint = current_app.config["GC_ARTICLES_API"]

    url = f"https://{base_endpoint}{auth_endpoint}/validate"

    headers = {"Authorization": "Bearer {}".format(token)}

    res = requests.post(url=url, headers=headers, timeout=REQUEST_TIMEOUT)

    return res.status_code == 200


def authenticate(username, password, base_endpoint) -> Union[str, None]:
    auth_endpoint = GC_ARTICLES_AUTH_API_ENDPOINT

    url = f"https://{base_endpoint}{auth_endpoint}"

    """If we have a token cached, check if it's still valid and return it"""
    if redis_client.get(GC_ARTICLES_AUTH_TOKEN_CACHE_KEY) is not None:
        token = redis_client.get(GC_ARTICLES_AUTH_TOKEN_CACHE_KEY)
        if validate_token(token):
            return token

    try:
        """Otherwise get a fresh one"""
        res = requests.post(url=url, data={"username": username, "password": password}, timeout=REQUEST_TIMEOUT)

        parsed = json.loads(res.text)

        redis_client.set(GC_ARTICLES_AUTH_TOKEN_CACHE_KEY, parsed["token"], ex=GC_ARTICLES_AUTH_TOKEN_CACHE_TTL)

        return parsed["token"]
    except Exception:
        return None


def _get_headers(auth_required=False):
    base_endpoint = current_app.config["GC_ARTICLES_API"]
    username = current_app.config["GC_ARTICLES_API_AUTH_USERNAME"]
    password = current_app.config["GC_ARTICLES_API_AUTH_PASSWORD"]
    waf_rate_bypass_secret = current_app.config["GC_ARTICLES_WAF_RATE_BYPASS_SECRET"]

    headers = {}
    if waf_rate_bypass_secret:
        headers["waf-rate-bypass"] = waf_rate_bypass_secret

    if auth_required:
        token = authenticate(username, password, base_endpoint)
        headers["Authorization"] = "Bearer {}".format(token)

    return headers
