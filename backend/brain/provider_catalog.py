"""Safe provider/model catalog access through the Pi brain bridge."""

from __future__ import annotations

import os
from pathlib import Path

import requests
from django.conf import settings


class ProviderCatalogError(Exception):
    """Raised when the Pi bridge cannot return a model catalog."""


def _read_key_file(path, key):
    try:
        lines = Path(path).read_text(encoding='utf-8').splitlines()
    except OSError:
        return ''
    prefix = f'{key}='
    for line in lines:
        if line.startswith(prefix):
            return line[len(prefix):]
    return ''


def _resolve_api_key(base_url):
    explicit = getattr(settings, 'BRAIN_API_KEY', '') or os.environ.get('BRAIN_API_KEY', '')
    if explicit:
        return explicit
    if 'hermes-brain' in (base_url or ''):
        return _read_key_file(Path.home() / '.hermes' / 'pi-hermes-bridge.env', 'BRIDGE_TOKEN')
    return ''


def _model_from_value(value, strip_resource_prefix=False):
    if isinstance(value, str):
        model_id = value
        metadata = {}
    elif isinstance(value, dict):
        model_id = value.get('id') or value.get('name') or value.get('model')
        metadata = value
    else:
        return None
    if not isinstance(model_id, str) or not model_id:
        return None
    if strip_resource_prefix and model_id.startswith('models/'):
        model_id = model_id[len('models/'):]
    model = {'id': model_id}
    for key in ('owned_by', 'provider'):
        value = metadata.get(key)
        if isinstance(value, str) and value:
            model[key] = value
    return model


def _normalise_models(values, strip_resource_prefix=False):
    if isinstance(values, dict):
        values = [
            {'id': model_id, **metadata} if isinstance(metadata, dict) else model_id
            for model_id, metadata in values.items()
        ]
    if not isinstance(values, list):
        return []
    models = []
    seen = set()
    for value in values:
        model = _model_from_value(value, strip_resource_prefix=strip_resource_prefix)
        if model and model['id'] not in seen:
            seen.add(model['id'])
            models.append(model)
    return models


def _normalise_catalog(payload):
    if isinstance(payload, dict) and isinstance(payload.get('providers'), list):
        groups = []
        by_id = {}
        for value in payload['providers']:
            if not isinstance(value, dict):
                continue
            provider_id = value.get('id') or value.get('provider')
            if not isinstance(provider_id, str) or not provider_id:
                continue
            group = {
                'id': provider_id,
                'name': value.get('name') or provider_id.replace('-', ' ').title(),
                'configured': bool(value.get('configured', True)),
                'models': _normalise_models(
                    value.get('models') or value.get('data') or [],
                    strip_resource_prefix=provider_id == 'google-gemini',
                ),
                'errors': [error for error in value.get('errors', []) if isinstance(error, str)],
            }
            existing = by_id.get(provider_id)
            if existing:
                existing['models'] = _normalise_models(existing['models'] + group['models'])
                existing['errors'] = list(dict.fromkeys(existing['errors'] + group['errors']))
            else:
                by_id[provider_id] = group
                groups.append(group)
        return groups

    if isinstance(payload, dict):
        values = payload.get('data')
        if values is None:
            values = payload.get('models', [])
    else:
        values = payload
    models = _normalise_models(values)
    return [{
        'id': 'hermes-codex',
        'name': 'Hermes / Codex',
        'configured': True,
        'models': models,
        'errors': [],
    }] if models else []


def get_provider_catalog():
    """Fetch safe provider/model metadata from the authenticated Pi bridge."""
    base_url = settings.BRAIN_BASE_URL.rstrip('/')
    api_key = _resolve_api_key(base_url)
    if not api_key:
        raise ProviderCatalogError('The brain bridge credential is not configured.')
    timeout = max(1, min(int(getattr(settings, 'BRAIN_MODEL_DISCOVERY_TIMEOUT', 15)), 30))
    try:
        response = requests.get(
            f'{base_url}/models',
            headers={
                'Authorization': f'Bearer {api_key}',
                'Content-Type': 'application/json',
            },
            timeout=timeout,
            verify=getattr(settings, 'BRAIN_CA_CERT', '') or True,
        )
    except requests.RequestException as exc:
        raise ProviderCatalogError('Could not reach the brain provider catalog.') from exc
    if response.status_code >= 400:
        raise ProviderCatalogError(f'The brain provider catalog returned HTTP {response.status_code}.')
    try:
        payload = response.json()
    except ValueError as exc:
        raise ProviderCatalogError('The brain provider catalog returned invalid JSON.') from exc

    providers = _normalise_catalog(payload)
    return {
        'providers': providers,
        'errors': list(dict.fromkeys(
            error
            for provider in providers
            for error in provider.get('errors', [])
        )),
    }


def catalog_model_ids(catalog, provider):
    """Return exact fetched IDs for one provider."""
    return {
        model['id']
        for item in catalog.get('providers', [])
        if item.get('id') == provider
        for model in item.get('models', [])
        if isinstance(model, dict) and isinstance(model.get('id'), str)
    }
