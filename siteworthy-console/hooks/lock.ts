// Copy of capabilities.lock.json; TestConsoleCapabilitiesLock checks complete equality.
export const LOCK = {
  "engine": "2.1.309",
  "server": {
    "name": "siteworthy",
    "protocol_version": "2025-06-18"
  },
  "tools": [
    "server_overview",
    "container_list",
    "image_list",
    "volume_list",
    "network_list",
    "dokploy_projects",
    "inventory_freshness",
    "host_packages",
    "care_status",
    "selected_operation",
    "care_events"
  ],
  "descriptions_sha256": "80a26017ba08bedaf8759f86b39d13eec59dce2cd0e422fb1fdfbed0552170b7",
  "package": {
    "name": "siteworthy-console",
    "version": "0.34.0"
  },
  "fixture": {
    "engine": "2.1.309",
    "surfaces": [
      "terminal",
      "desktop"
    ]
  },
  "capabilities": [
    "console.read",
    "context.select",
    "prompt.submit.context"
  ],
  "introspection": {
    "engine_capabilities": "unavailable",
    "mcp_tools": "unavailable"
  },
  "native_acceptance": {
    "terminal": false,
    "desktop": false
  },
  "source": {
    "repository": "masonjames/siteworthy",
    "files": {
      ".claude-plugin/icon.png": "3ed31c4ed3e521a3602914daec7209aaafcfed6e3f3208ea78e45ab20c11772c",
      ".claude-plugin/plugin.json": "1d7b29a8967cf4894c86cfad383b3f139b99f4dbefe1c0de1d8b666c5c5c99b6",
      "LICENSE": "77bac66846ce67a5e32db12cbfe4f5c127b72ee31e0658ee84beb733032d238b",
      "README.md": "922187c412fe1adb00e164da0a3dc54680d768a135873377ec1ae53906fbdea4",
      "hooks/core.ts": "ab787c9b74e2cd0c1e06d7c415a2b3bf1189c3a2c28c0bd741c7c5860db51dfd",
      "hooks/hooks.json": "7be39021b8af0d08b9d8dfd0930c5cd3ea3689d61a2e8e3abd9807ab13b2062e",
      "hooks/register.tsx": "ae9b7af5223a56dfeaf6ebb66cd52e66be4f3974492e7d3e92396326e4b3da45",
      "tests/conformance.test.tsx": "bfa3cd2199da514c406d69bbde405d31de54450a1acc66f6f8999334005e3683",
      "tests/fixtures.ts": "1ad95c6242dc19233a24f15d6ddd7a9c6c9e7305c2eb4f6de83fbd00d9a7df5e",
      "tests/register.test.tsx": "c71be8907b1b48ebb4fbf325ee4b4d1310980394329d72592b742fd133da9eea",
      "tests/scenarios.ts": "b3657ac9ba73c804f795a421bd4c7f9b78010d328c3309b5d88bb8d1b9520250",
      "types/index.d.ts": "553a927ffc2ed133021953f78ef11f7f6a2131e611a9e4d2d3f5361a39eecd78"
    }
  }
} as const
