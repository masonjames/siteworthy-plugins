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
    "version": "0.32.0"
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
      ".claude-plugin/plugin.json": "8ffb9ba0e0529ed96792b3290c8839cd9855334ae7c8a1d836aa3a41eaa6e8a5",
      "LICENSE": "2baf9f0b30c701ac4dd75afc1e0071d65b78431bb4d95082d82929ed83285788",
      "README.md": "922187c412fe1adb00e164da0a3dc54680d768a135873377ec1ae53906fbdea4",
      "hooks/core.ts": "695879fbe9e885fbb9e2e3c297bb8d5df8aca6ddccef16d46e1efd873653aacf",
      "hooks/hooks.json": "7be39021b8af0d08b9d8dfd0930c5cd3ea3689d61a2e8e3abd9807ab13b2062e",
      "hooks/register.tsx": "950599cded9f2f308cd7568915c16604ca4a866090f65859a20f630b52e2f2ce",
      "tests/conformance.test.tsx": "bfa3cd2199da514c406d69bbde405d31de54450a1acc66f6f8999334005e3683",
      "tests/fixtures.ts": "1ad95c6242dc19233a24f15d6ddd7a9c6c9e7305c2eb4f6de83fbd00d9a7df5e",
      "tests/register.test.tsx": "551c8e2e13af477593c16f1c151181de2589d7f567f8260f23878c3b0d39842f",
      "tests/scenarios.ts": "7e18e039c4432386d64aac6ca860a50e230805a7524e28c81aacf7682c26a47d",
      "types/index.d.ts": "553a927ffc2ed133021953f78ef11f7f6a2131e611a9e4d2d3f5361a39eecd78"
    }
  }
} as const
