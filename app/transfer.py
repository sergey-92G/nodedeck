"""Единый перенос карточек, групп и учётных данных."""

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app.auth import get_current_user
import base64
import json
import hashlib
import ipaddress
import os
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select, text
from app.group_hierarchy import has_group_cycle
from app.database import get_db
from app.models import Service, ApiKey
from app.service_groups import ServiceGroup, GroupMember, GroupParent, CardOrder
from app.vault_records import MAX_MANUAL_LINKS, CredentialInput, CredentialDetails, CredentialLink, key_output, save_key
from app.vault import decrypt_secret
from app.protocols import PROTOCOLS
from app.transfer_models import TransferDocument, EncryptedTransferDocument, TransferValidationError, MAX_TRANSFER_BYTES, DEFAULT_PORTS, card_endpoint

router = APIRouter(prefix="/api/transfer", dependencies=[Depends(get_current_user)])


def transfer_url(service):
    # У карточки устройства может не быть ссылки для открытия.
    if service.url == "#":
        host = f"[{service.host}]" if ":" in service.host else service.host
        if service.port:
            protocol = (service.protocol or "tcp").lower()
            scheme = protocol if protocol in PROTOCOLS | {"tcp", "udp", "sftp"} and protocol != "host" else "tcp"
            return f"{scheme}://{host}:{service.port}"
        return f"host://{host}"
    return service.url


async def validate_group_hierarchy(db, groups):
    saved = {g.id: g.name for g in (await db.scalars(select(ServiceGroup))).all()}
    parents = {saved[child]: saved[parent] for child, parent in
               (await db.execute(select(GroupParent.group_id, GroupParent.parent_id))).all()}
    additions = {}
    names = {g["ref"]: g["name"].strip() for g in groups}
    for group in groups:
        if group.get("parent") is None:
            continue
        child, parent = names[group["ref"]], names[group["parent"]]
        if child in parents and parents[child] != parent:
            raise HTTPException(409, "Группа уже находится в другой родительской группе")
        if child not in parents:
            additions[child] = parent
        parents[child] = parent
    if has_group_cycle(parents):
        raise HTTPException(409, "Импорт создаёт цикл групп. Измените вложенность в файле")
    return additions


class TransferRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str | None = Field(default=None, min_length=12, max_length=1024)
    document: dict | None = None
    selected_refs: list[str] | None = Field(default=None, max_length=10000)
    include_unlinked_credentials: bool = False
    include_all_groups: bool = False


def cipher(password, salt):
    key = Scrypt(salt=salt, length=32, n=16384, r=8, p=1).derive(password.encode())
    return Fernet(base64.urlsafe_b64encode(key))


class VaultExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str = Field(min_length=12, max_length=1024)


@router.post("/vault-export")
async def export_vault(spec: VaultExportRequest, db=Depends(get_db)):
    return await export_cards(TransferRequest(password=spec.password), db)


@router.post("/export")
async def export_cards(spec: TransferRequest, db=Depends(get_db)):
    groups = (await db.scalars(select(ServiceGroup))).all()
    parents = dict((await db.execute(select(GroupParent.group_id, GroupParent.parent_id))).all())
    members = dict((await db.execute(select(GroupMember.service_id, GroupMember.group_id))).all())
    services = (await db.scalars(select(Service))).all()
    orders = {row.scope: row.service_ids for row in (await db.scalars(select(CardOrder))).all()}
    def positions(service):
        scopes = {"ip": f"ip:{service.host}", "manual": f"manual:{members.get(service.id, 'none')}"}
        return {mode: orders[scope].index(service.id) for mode, scope in scopes.items()
                if service.id in orders.get(scope, [])}
    document = {"format": "netdash-cards", "version": 1,
        "groups": [{"ref": str(g.id), "name": g.name, "parent": str(parents[g.id]) if g.id in parents else None} for g in groups],
        "cards": [{"ref": str(s.id), "name": s.name, "url": transfer_url(s), "protocol": s.protocol,
                   "icon": s.icon, "icon_url": s.icon_url, "description": s.description,
                   "group": str(members[s.id]) if s.id in members else None,
                   "primary_action": s.primary_action, "pinned": s.pinned,
                   "links": s.links, "service_notes": s.service_notes, "mac_address": s.mac_address, "has_login": s.has_login,
                   "wol_enabled": s.wol_enabled, "wol_port": s.wol_port,
                   "sol_port": s.sol_port, "broadcast_ip": s.broadcast_ip,
                   "order": positions(s)} for s in services],
        "credentials": []}
    if spec.password:
        for key in (await db.scalars(select(ApiKey))).all():
            meta = await key_output(db, key, services)
            details = await db.get(CredentialDetails, key.id)
            document["credentials"].append({
                **{field: meta[field] for field in ("name", "kind", "username", "url", "notes", "pinned", "public_key")},
                "secret": decrypt_secret(key.secret_encrypted),
                "passphrase": decrypt_secret(details.passphrase_encrypted) if details and details.passphrase_encrypted else None,
                "cards": [str(sid) for sid in meta["service_ids"]],
                "manual_cards": [str(sid) for sid in meta["manual_service_ids"]]})
    document = normalize_document(document)
    if spec.password:
        salt = os.urandom(16)
        document = EncryptedTransferDocument(
            format="netdash-encrypted", version=1,
            salt=base64.urlsafe_b64encode(salt).decode(),
            payload=cipher(spec.password, salt).encrypt(json.dumps(document, ensure_ascii=False).encode()).decode(),
        ).model_dump()
    if len(json.dumps(document, ensure_ascii=False, indent=2).encode()) > MAX_TRANSFER_BYTES:
        raise HTTPException(422, "Экспорт превышает размер 5 МБ, допустимый для импорта")
    return JSONResponse(document, headers={"Cache-Control": "no-store", "Content-Disposition": 'attachment; filename="netdash-export.json"'})


def card_identity(url):
    address = urlsplit(url)
    port = address.port if address.port is not None else DEFAULT_PORTS.get(address.scheme, 0)
    host = (address.hostname or "").lower()
    try:
        host = str(ipaddress.ip_address(host))
    except ValueError:
        pass
    return (address.scheme.lower(), host, port,
            address.path or "/", address.query, address.fragment)


def credential_identity(record):
    values = [record.get(field) or "" for field in
              ("kind", "username", "secret", "public_key", "passphrase")]
    if record.get("kind") != "ssh":
        values[3:] = ["", ""]
    url = record.get("url") or ""
    try:
        parsed = urlsplit(url)
        # Якорь страницы не создаёт новый доступ; путь и параметры сохраняются.
        address = card_identity(parsed._replace(fragment="").geturl()) if parsed.hostname else url
    except ValueError:
        address = url
    values.extend((address, (record.get("name") or "").strip(),
                   record.get("notes") or "", bool(record.get("pinned"))))
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).digest()


def normalize_document(document, *, template=False):
    # Значения полей, особенно секретов, не попадают в сообщения об ошибках.
    try:
        normalized = TransferDocument.model_validate(document).model_dump()
    except ValidationError as error:
        issue = error.errors(include_input=False, include_url=False)[0]
        path = issue["loc"]
        if issue["type"] == "extra_forbidden":
            # Неизвестное имя поля также может содержать конфиденциальные данные.
            path = path[:-1]
        labels = {"cards": "Карточка", "groups": "Группа", "credentials": "Доступ"}
        if len(path) > 1 and path[0] in labels and isinstance(path[1], int):
            location = f"{labels[path[0]]} №{path[1] + 1}"
            if len(path) > 2:
                # Ключи словаря order поступают из файла и могут содержать секрет.
                fields = path[2:3] if path[2] == "order" else path[2:]
                location += ": " + ".".join(str(part) for part in fields)
        else:
            location = ".".join(str(part) for part in path) or "Структура документа"
        # Сообщения наших валидаторов описывают правила, не входные значения.
        rule_error = issue.get("ctx", {}).get("error")
        reason = ("Удалите неизвестное поле" if issue["type"] == "extra_forbidden" else
                  str(rule_error) if isinstance(rule_error, TransferValidationError) else
                  "Проверьте тип, допустимое значение и длину поля")
        raise HTTPException(422, f"{location}. {reason}") from None
    if not template:
        for index, record in enumerate(normalized["credentials"], 1):
            if not record["secret"]:
                raise HTTPException(422, f"Доступ №{index}: заполните secret или удалите запись из credentials")
    return normalized


def parse_transfer(spec: TransferRequest):
    document = spec.document
    if not isinstance(document, dict) or len(json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode()) > MAX_TRANSFER_BYTES:
        raise HTTPException(422, "Некорректный JSON или превышен размер 5 МБ")
    if document.get("format") == "netdash-encrypted":
        try:
            document = EncryptedTransferDocument.model_validate(document).model_dump()
            if not spec.password:
                raise ValueError()
            salt = base64.urlsafe_b64decode(document["salt"])
            if len(salt) != 16:
                raise ValueError()
            document = json.loads(cipher(spec.password, salt).decrypt(document["payload"].encode()))
        except (ValueError, KeyError, TypeError, InvalidToken, AttributeError):
            raise HTTPException(422, "Неверный пароль или повреждённый файл") from None
    document = normalize_document(document)
    return document["groups"], [(card, *card_endpoint(card["url"])) for card in document["cards"]], document["credentials"]


def select_transfer(spec):
    groups, parsed_cards, credentials = parse_transfer(spec)
    if spec.selected_refs is not None:
        selected = set(spec.selected_refs)
        available = {source["ref"] for source, _, _ in parsed_cards}
        if not selected <= available or (not selected and not spec.include_unlinked_credentials and not spec.include_all_groups):
            raise HTTPException(422, "Выберите карточки для импорта")
        parsed_cards = [item for item in parsed_cards if item[0]["ref"] in selected]
        credentials = [{**item, "cards": [ref for ref in item["cards"] if ref in selected],
                        "manual_cards": [ref for ref in item.get("manual_cards", item["cards"]) if ref in selected]}
                       for item in credentials if selected.intersection(item["cards"]) or
                       (not item["cards"] and spec.include_unlinked_credentials)]
        if not spec.include_all_groups:
            parents = {group["ref"]: group["parent"] for group in groups}
            needed = set()
            for card, _, _ in parsed_cards:
                ref = card.get("group")
                while ref is not None and ref not in needed:
                    needed.add(ref)
                    ref = parents[ref]
            groups = [group for group in groups if group["ref"] in needed]
    return groups, parsed_cards, credentials


CARD_TEXT_FIELDS = ("name", "protocol", "icon", "icon_url", "description", "service_notes", "mac_address")
CARD_OPTIONAL_FIELDS = ("wol_port", "sol_port", "broadcast_ip")


def supplement_card(saved, incoming):
    """Дополняем только пустые поля; одинаковое правило для просмотра и записи."""
    result = dict(saved)
    for field in CARD_TEXT_FIELDS:
        if not (result.get(field) or "").strip() and incoming.get(field):
            result[field] = incoming[field]
    for field in CARD_OPTIONAL_FIELDS:
        if result.get(field) is None and incoming.get(field) is not None:
            result[field] = incoming[field]
    links = {link["url"]: link for link in result.get("links", [])}
    for link in incoming.get("links", []):
        links.setdefault(link["url"], link)
    result["links"] = list(links.values())
    return result


async def validate_transfer_merge(db, groups, parsed_cards):
    # Проверяем объединённый результат до записи, включая повторы внутри файла.
    additions = await validate_group_hierarchy(db, groups)
    links_by_card = {}
    for record in (await db.scalars(select(Service).order_by(Service.id))).all():
        links_by_card.setdefault(card_identity(transfer_url(record)), {link["url"] for link in record.links})
    for index, (card, _, _) in enumerate(parsed_cards, 1):
        links = links_by_card.setdefault(card_identity(card["url"]), set())
        links.update(link["url"] for link in card["links"])
        if len(links) > 50:
            raise HTTPException(422, f"Карточка №{index}: после объединения будет более 50 дополнительных ссылок")
    return additions


@router.post("/preview")
async def preview_cards(spec: TransferRequest, db=Depends(get_db)):
    groups, parsed_cards, credentials = select_transfer(spec)
    merge_warning = None
    try:
        await validate_transfer_merge(db, groups, parsed_cards)
    except HTTPException as exc:
        if exc.status_code not in (409, 422):
            raise
        merge_warning = exc.detail
    existing = {}
    for record in (await db.scalars(select(Service).order_by(Service.id))).all():
        existing.setdefault(card_identity(transfer_url(record)), record)
    saved_groups = {g.id: g.name for g in (await db.scalars(select(ServiceGroup))).all()}
    memberships = dict((await db.execute(select(GroupMember.service_id, GroupMember.group_id))).all())
    incoming_groups = {g["ref"]: g["name"].strip() for g in groups}
    cards, references = {}, {}
    for source, host, port in parsed_cards:
        identity = card_identity(source["url"])
        references[source["ref"]] = identity
        if identity not in cards:
            record = existing.get(identity)
            cards[identity] = {
                "name": record.name if record else source["name"].strip(),
                "host": record.host if record else host,
                "port": record.port if record else port,
                "protocol": record.protocol if record else source.get("protocol") or urlsplit(source["url"]).scheme,
                "icon": record.icon if record else source.get("icon") or "globe",
                "group": saved_groups.get(memberships.get(record.id)) if record else None,
                **({field: getattr(record, field) for field in (*CARD_OPTIONAL_FIELDS, "icon_url", "description", "service_notes", "mac_address", "links")} if record else {"links": []}),
                "existing": record is not None,
                "refs": [],
            }
        card = cards[identity]
        card["refs"].append(source["ref"])
        merged = supplement_card(card, source)
        card.update(merged)
        if not card["group"] and source.get("group") is not None:
            card["group"] = incoming_groups[source["group"]]
    access_counts = {identity: set() for identity in cards}
    for credential in credentials:
        fingerprint = credential_identity(CredentialInput(**{k: v for k, v in credential.items() if k not in ("cards", "manual_cards")}).model_dump())
        for ref in credential["cards"]:
            access_counts[references[ref]].add(fingerprint)
    preview_fields = ("name", "host", "port", "protocol", "icon", "group", "existing", "refs")
    result = [
        {**{field: card[field] for field in preview_fields}, "credentials": len(access_counts[identity])}
        for identity, card in cards.items()
    ]
    return JSONResponse({"cards": result, "merge_warning": merge_warning, "unlinked_credentials": sum(not item["cards"] for item in credentials), "groups": len(groups)}, headers={"Cache-Control": "no-store"})


@router.post("/import")
async def import_cards(spec: TransferRequest, db=Depends(get_db)):
    groups, parsed_cards, credentials = select_transfer(spec)
    await db.execute(text("BEGIN IMMEDIATE"))
    additions = await validate_transfer_merge(db, groups, parsed_cards)
    existing_groups = {g.name: g for g in (await db.scalars(select(ServiceGroup))).all()}
    existing_cards = {}
    for record in (await db.scalars(select(Service).order_by(Service.id))).all():
        existing_cards.setdefault(card_identity(transfer_url(record)), record)
    memberships = dict((await db.execute(select(GroupMember.service_id, GroupMember.group_id))).all())
    group_ids, card_ids, new_groups = {}, {}, set()
    created_ids, updated_cards = set(), set()
    created_credentials, reused_credentials = 0, 0
    for g in groups:
        name = g["name"].strip()
        record = existing_groups.get(name)
        if record is None:
            record = ServiceGroup(name=name)
            db.add(record)
            await db.flush()
            existing_groups[name] = record
            new_groups.add(record.id)
        group_ids[g["ref"]] = record.id
    for child, parent in additions.items():
        db.add(GroupParent(group_id=existing_groups[child].id, parent_id=existing_groups[parent].id))
    for s, host, port in parsed_cards:
        identity = card_identity(s["url"])
        record = existing_cards.get(identity)
        if record is None:
            record = Service(links=s.get("links", []), name=s["name"].strip(), url=s["url"], host=host, port=port,
                             protocol=s.get("protocol") or urlsplit(s["url"]).scheme, icon=s.get("icon") or "globe",
                             icon_url=s.get("icon_url"), description=s.get("description"),
                             service_notes=s.get("service_notes"), mac_address=s.get("mac_address"),
                             has_login=s.get("has_login", False), pinned=s.get("pinned", False),
                             wol_enabled=s.get("wol_enabled", False), wol_port=s.get("wol_port"),
                             sol_port=s.get("sol_port"), broadcast_ip=s.get("broadcast_ip"),
                             auto_discovered=False, customized=True)
            record.primary_action = s.get("primary_action", "auto")
            db.add(record)
            await db.flush()
            existing_cards[identity] = record
            created_ids.add(record.id)
        else:
            saved = {field: getattr(record, field) for field in (*CARD_TEXT_FIELDS, *CARD_OPTIONAL_FIELDS, "links")}
            merged = supplement_card(saved, s)
            for field, value in merged.items():
                if saved[field] != value:
                    setattr(record, field, value)
                    record.customized = True
                    updated_cards.add(record.id)
        card_ids[s["ref"]] = record.id
        if s.get("group") is not None and record.id not in memberships:
            group_id = group_ids[s["group"]]
            db.add(GroupMember(service_id=record.id, group_id=group_id))
            memberships[record.id] = group_id
            updated_cards.add(record.id)
    known_credentials = {}
    keys = (await db.scalars(select(ApiKey).order_by(ApiKey.id))).all() if credentials else []
    for key in keys:
        # Для объединения нужны только явно сохранённые связи.
        meta = await key_output(db, key, [])
        details = await db.get(CredentialDetails, key.id)
        identity = credential_identity({**meta, "secret": decrypt_secret(key.secret_encrypted),
            "passphrase": decrypt_secret(details.passphrase_encrypted) if details and details.passphrase_encrypted else None})
        known_credentials.setdefault(identity, (key, set(meta["manual_service_ids"])))
    for credential in credentials:
        incoming = CredentialInput(**{k: v for k, v in credential.items() if k not in ("cards", "manual_cards")},
                                   service_ids=sorted({card_ids[ref] for ref in credential.get("manual_cards", credential["cards"])}))
        identity = credential_identity(incoming.model_dump())
        existing = known_credentials.get(identity)
        if existing is None:
            key = await save_key(db, incoming)
            known_credentials[identity] = (key, set(incoming.service_ids))
            created_credentials += 1
        else:
            key, linked_ids = existing
            new_links = set(incoming.service_ids) - linked_ids
            if new_links and len(linked_ids) + len(new_links) > MAX_MANUAL_LINKS:
                raise HTTPException(422, f"После объединения у доступа будет более {MAX_MANUAL_LINKS} ручных связей")
            for service_id in new_links:
                db.add(CredentialLink(key_id=key.id, service_id=service_id))
                linked_ids.add(service_id)
            reused_credentials += 1
    incoming_orders = {}
    for source, host, _ in parsed_cards:
        service_id = card_ids[source["ref"]]
        saved_host = existing_cards[card_identity(source["url"])].host
        for mode, position in source.get("order", {}).items():
            scope = f"ip:{saved_host}" if mode == "ip" else f"manual:{memberships.get(service_id, 'none')}"
            incoming_orders.setdefault(scope, []).append((position, service_id))
    for scope, entries in incoming_orders.items():
        row = await db.get(CardOrder, scope)
        ordered = list(row.service_ids) if row else []
        for _, service_id in sorted(entries):
            if service_id not in ordered:
                ordered.append(service_id)
        if row:
            row.service_ids = ordered
        else:
            db.add(CardOrder(scope=scope, service_ids=ordered))
    await db.commit()
    return {"cards": len(created_ids), "updated_cards": len(updated_cards - created_ids), "groups": len(new_groups),
            "credentials": created_credentials, "reused_credentials": reused_credentials}



@router.get("/template")
async def download_template():
    return JSONResponse(
        normalize_document({
            "format": "netdash-cards",
            "version": 1,
            "groups": [
                {"ref": "example-group", "name": "Пример группы", "parent": None},
                {"ref": "example-subgroup", "name": "Пример подгруппы", "parent": "example-group"},
            ],
            "cards": [{
                "ref": "example-card", "name": "Пример приложения",
                "url": "https://app.example.invalid:8443/", "protocol": "https",
                "icon": "globe", "description": "Вымышленный пример: замените перед импортом",
                "group": "example-group", "primary_action": "open", "pinned": False,
                "links": [{"name": "Документация", "url": "https://docs.example.invalid/"}],
                "icon_url": None,
                "service_notes": "Замените примеры перед импортом. Основной url — адрес приложения без логина и пароля. Дополнительные HTTP/HTTPS-ссылки храните в links. ref должен быть уникальным; group ссылается на ref группы. Допустимы группа и один уровень подгрупп.",
                "mac_address": None, "has_login": True,
                "wol_enabled": False, "wol_port": None, "sol_port": None, "broadcast_ip": None,
                "order": {"ip": 0, "manual": 0},
            }, {
                "ref": "example-ssh", "name": "Пример SSH",
                "url": "ssh://192.0.2.10:22", "protocol": "ssh",
                "icon": "terminal", "description": "Вымышленный SSH-сервер",
                "group": "example-subgroup", "primary_action": "copy", "pinned": False,
                "links": [], "icon_url": None,
                "service_notes": "Логин и ключи укажите в credentials. Для автоматической связи IP и порт в адресе секрета должны совпадать с карточкой.",
                "mac_address": None, "has_login": True, "wol_enabled": False,
                "wol_port": None, "sol_port": None, "broadcast_ip": None,
                "order": {"ip": 1, "manual": 1},
            }, {
                "ref": "example-vless", "name": "Пример VLESS",
                "url": "tcp://192.0.2.20:443", "protocol": "tcp",
                "icon": "globe", "description": "Вымышленный VPN-сервер",
                "group": "example-subgroup", "primary_action": "copy", "pinned": False,
                "links": [], "icon_url": None,
                "service_notes": "Полную VLESS-ссылку храните только в secret записи kind=token. В url карточки и секрета укажите TCP-адрес сервера с портом.",
                "mac_address": None, "has_login": True, "wol_enabled": False,
                "wol_port": None, "sol_port": None, "broadcast_ip": None,
                "order": {"ip": 2, "manual": 2},
            }],
            "credentials": [
                {
                    "name": "Основной доступ", "kind": "password",
                    "username": "", "secret": "", "passphrase": None,
                    "url": "https://app.example.invalid:8443/",
                    "notes": "Заполните username и secret или удалите запись: пустой secret не импортируется. Для нескольких доступов добавляйте записи в credentials. В cards укажите ref связанных карточек. Для автоматической связи используйте точный IP:порт, а не только IP.",
                    "pinned": False, "cards": ["example-card"],
                },
                {
                    "name": "Дополнительный доступ", "kind": "password",
                    "username": "", "secret": "", "passphrase": None,
                    "url": "https://app.example.invalid:8443/",
                    "notes": "Ещё один логин и пароль для того же приложения. Заполните или удалите запись.",
                    "pinned": False, "cards": ["example-card"],
                },
                {
                    "name": "SSH-ключ", "kind": "ssh",
                    "username": "", "secret": "", "public_key": "", "passphrase": "",
                    "url": "ssh://192.0.2.10:22",
                    "notes": "В public_key вставьте открытый ключ, в secret — полный закрытый ключ; перенос строки внутри JSON-строки кодируется как обратная косая черта и буква n. В passphrase укажите пароль ключа, если он задан. Заполните или удалите запись.",
                    "pinned": False, "cards": ["example-ssh"],
                },
                {
                    "name": "API-ключ", "kind": "api_key",
                    "username": "", "secret": "", "passphrase": None,
                    "url": "https://app.example.invalid:8443/",
                    "notes": "В secret укажите API-ключ. Заполните или удалите запись.",
                    "pinned": False, "cards": ["example-card"],
                },
                {
                    "name": "VLESS-подключение", "kind": "token",
                    "username": "", "secret": "", "passphrase": None,
                    "url": "tcp://192.0.2.20:443",
                    "notes": "В secret вставьте полную vless:// ссылку со всеми параметрами. Не помещайте её в url, links или заметки карточки. Для нескольких подключений создайте отдельные записи. Заполните или удалите запись.",
                    "pinned": False, "cards": ["example-vless"],
                },
            ],
        }, template=True),
        headers={"Content-Disposition": 'attachment; filename="netdash-template.json"',
                 "Cache-Control": "no-store"},
    )
