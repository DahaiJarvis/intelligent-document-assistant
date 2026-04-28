python3 -c "
import secrets, json

print('=== 本地密钥生成结果 ===')
print()
print(f'SECRET_KEY={secrets.token_hex(32)}')
print(f'JWT_SECRET_KEY={secrets.token_hex(32)}')
print(f'MCP_API_KEY=mcp-{secrets.token_urlsafe(32)}')
print()

mcp_keys = {
    secrets.token_urlsafe(24): {'name': 'agent-1', 'permissions': ['*'], 'rate_limit': '100/minute'},
    secrets.token_urlsafe(24): {'name': 'agent-2', 'permissions': ['knowledge_search'], 'rate_limit': '50/minute'},
}
print(f'MCP_API_KEYS={json.dumps(mcp_keys)}')
"