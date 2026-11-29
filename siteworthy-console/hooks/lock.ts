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
  "descriptions_sha256": "0c04eff42ee149d19b751024fbb95aa3406c4770c6162841539ce60b7a83fff2",
  "package": {
    "name": "siteworthy-console",
    "version": "0.1.0"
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
      ".claude-plugin/plugin.json": "30fe400e8ee3c1508d40a0b7e4f9b8526c88d067474ca320c5d6db671e74ff4d",
      "README.md": "88bfeacda6073e6c3748372992eb18d25d3198771bd73a4c78a076715be06e58",
      "hooks/core.ts": "1464ad1f5a118f0e348f070d71088a3934ba706e2c78aa799b66c8b8ca9d0687",
      "hooks/hooks.json": "7be39021b8af0d08b9d8dfd0930c5cd3ea3689d61a2e8e3abd9807ab13b2062e",
      "hooks/register.tsx": "3ed800ef47a536e331b15c25f923f3bff1699a633071e13e6592f1842945b86c",
      "tests/conformance.test.tsx": "ec9f9b1fbc5a3381babf4464ecac272b50ef2a4b9165be3dbdf59c04d78f31b5",
      "tests/fixtures.ts": "4fae7723e69557b2db7b34a6ce0933f315c054950791ad83f803398e0bebf143",
      "tests/register.test.tsx": "45fdb10e3ce992a68c3f49a6a45d050e392b0583a5f1d984bd965dd0aec2dec8",
      "tests/scenarios.ts": "a9629b4d271d36f1b270a9e6480356b52e42d67213f316476465c3f92de96503",
      "types/index.d.ts": "c0de0643e1dd842388d22225105aa31c69c19d187616349e6898b648647a9b88"
    }
  }
} as const
