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
  "descriptions_sha256": "d096c87247134229c1122ce8d4620353348f65aa74e1ab9f6437b3ca59f75f3c",
  "package": {
    "name": "siteworthy-console",
    "version": "0.21.0"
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
      ".claude-plugin/plugin.json": "af235c944668d163170ca40185c8b422bb949d9cdcddc3b12bc1ddb273f94343",
      "README.md": "9f3090cbe11b6d59f0abfa9033f6b6522f5a7465ba8145d7f7b98776a703b789",
      "hooks/core.ts": "b7c98a2c6b46505ebc81d297b508a14e5bf35cf488161313c417f545f22cc5d4",
      "hooks/hooks.json": "7be39021b8af0d08b9d8dfd0930c5cd3ea3689d61a2e8e3abd9807ab13b2062e",
      "hooks/register.tsx": "5c328b9c6df99e84c1d4291c05e7edf197700e368dba8aa862af13ec041ec714",
      "tests/conformance.test.tsx": "a64571ed88ed3c6d073c9f377634826bb872749a5d658db06e45a6a2ea034734",
      "tests/fixtures.ts": "4fae7723e69557b2db7b34a6ce0933f315c054950791ad83f803398e0bebf143",
      "tests/register.test.tsx": "62a0d444256ca0e2c4489258e5facf74f631304ccbbc4711f8e5974f73d591bb",
      "tests/scenarios.ts": "c836d3188375931b6885d587390a0ad18734145b80e05dd1374e574ad5c168b2",
      "types/index.d.ts": "fb89c7471e0c1e004a121adc7d95b91ef3eba8771e26ff41953926968d1ab674"
    }
  }
} as const
