#!/usr/bin/env python3
"""Publish the native tracer using the exact bridge transport and trusted CA."""
import asyncio
import ssl
import sys

import aiohttp
from ntfy4zulip.ntfy import NtfyClient


async def main():
    context = ssl.create_default_context(cafile=sys.argv[1])
    async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=context)) as session:
        client = NtfyClient(session=session, host='https://127.0.0.1:18766', auth_token=None)
        if not await client.send(topic='synthetic_ntf_01', title='NTF-01 tracer',
                                 message='Synthetic notification', priority=5,
                                 source='isolated-native-qa'):
            raise SystemExit('Synthetic bridge publish failed')
        print('Exact bridge transport publish PASS')


if __name__ == '__main__':
    asyncio.run(main())
