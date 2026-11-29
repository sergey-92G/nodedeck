"""Regression cases for credential CSV ambiguity and matching; synthetic data only."""
import asyncio
import csv
import io

import pytest
from fastapi import HTTPException, Response
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.database import Base
from app.vault_records import CsvInput, CsvApply, csv_rows, origin, preview_csv, apply_csv


@pytest.mark.parametrize('text', [
    'url,username,password,password\nhttps://example.test,u,first,second\n',
    'url,username,password\nhttps://example.test,u,secret,extra\n',
    'url,username,password\nhttps://example.test,u\n',
    'url,username,password\nhttps://example.test,u,"unterminated\n',
    'url,username,password,\nhttps://example.test,u,secret,value\n',
])
def test_reject_ambiguous_csv(text):
    with pytest.raises(HTTPException) as error:
        csv_rows(text)
    assert error.value.status_code == 422
    assert 'secret' not in str(error.value.detail)


def test_csv_limit_and_quoted_multiline():
    header = 'url,username,password\n'
    row = 'https://example.test,u,synthetic\n'
    assert len(csv_rows(header + row * 1000)) == 1000
    with pytest.raises(HTTPException) as error:
        csv_rows(header + row * 1001)
    assert error.value.status_code == 422
    assert csv_rows('\ufeff' + header + 'https://example.test,u,"a,b\nc"\n')[0]['password'] == 'a,b\nc'


@pytest.mark.parametrize('url', ['http://example.test:0', 'https://example.test:0', 'http://example.test:65536'])
def test_invalid_ports_do_not_match_default(url):
    assert origin(url) is None


def test_origin_default_ports():
    assert origin('https://EXAMPLE.test./path') == origin('https://example.test:443/other')
    assert origin('http://example.test:8080')[2] == 8080


def test_invalid_csv_row_does_not_block_valid_row(tmp_path):
    async def run():
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'csv.db'}")
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(['name', 'url', 'username', 'password'])
        writer.writerow(['x' * 129, 'https://example.test', 'user', 'synthetic'])
        writer.writerow(['valid', 'https://example.test', 'user', 'synthetic'])
        writer.writerow(['duplicate', 'https://example.test', 'user', 'synthetic'])
        try:
            async with factory() as db:
                preview = await preview_csv(CsvInput(text=output.getvalue()), Response(), db)
                assert [row['status'] for row in preview] == ['invalid', 'unmatched', 'conflict']
                result = await apply_csv(CsvApply(text=output.getvalue(), selections={1: []}), db)
                assert result == {'created': 1}
                preview = await preview_csv(CsvInput(text=output.getvalue()), Response(), db)
                assert preview[1]['status'] == 'duplicate'
        finally:
            await engine.dispose()
    asyncio.run(run())
