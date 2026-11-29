"""Response-based protocol recognition."""

PROTOCOLS = {
    'afp', 'amqp', 'amqps', 'cassandra', 'couchdb', 'dns',
    'docker', 'elasticsearch', 'ftp', 'ftps', 'grpc', 'host',
    'http', 'https', 'imap', 'imaps', 'ipp', 'iscsi',
    'java-rmi', 'jetdirect', 'ldap', 'ldaps', 'memcached', 'mongodb',
    'mqtt', 'msrpc', 'mssql', 'mysql', 'nfs', 'ntp',
    'oracle', 'pop3', 'pop3s', 'postgresql', 'printer', 'rdp',
    'redis', 'rpcbind', 'rsync', 'rtsp', 'sip', 'smb',
    'smtp', 'smtps', 'snmp', 'ssh', 'telnet', 'upnp',
    'vnc', 'webdav', 'winrm', 'x11',
}

NMAP_ALIASES = {
    'afp': 'afp',
    'domain': 'dns',
    'http-alt': 'http',
    'http-proxy': 'http',
    'microsoft-ds': 'smb',
    'mongod': 'mongodb',
    'ms-sql-s': 'mssql',
    'ms-wbt-server': 'rdp',
    'netbios-ssn': 'smb',
    'netprinter': 'jetdirect',
    'oracle-tns': 'oracle',
    'pdl-datastream': 'jetdirect',
    'rmiregistry': 'java-rmi',
    'ssl/http': 'https',
    'ssl/https': 'https',
    'submission': 'smtp',
}

def nmap_protocol(evidence: dict) -> str | None:
    """Only response-based Nmap matches confirm a protocol; tables are hints."""
    if evidence.get("method") != "probed":
        return None
    try:
        if int(evidence.get("conf", "10")) < 8:
            return None
    except (ValueError, TypeError):
        return None
    name = str(evidence.get("name", "")).lower()
    protocol = NMAP_ALIASES.get(name, name)
    if evidence.get("tunnel") == "ssl":
        protocol = {"http": "https", "ftp": "ftps", "smtp": "smtps", "imap": "imaps",
                    "pop3": "pop3s", "ldap": "ldaps", "amqp": "amqps"}.get(protocol, protocol)
    return protocol if protocol in PROTOCOLS else None
