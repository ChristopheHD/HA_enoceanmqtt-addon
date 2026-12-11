import os
import subprocess
import tempfile
import unittest
from pathlib import Path


INIT_SCRIPT = (
    Path(__file__).parents[1]
    / "addon"
    / "rootfs"
    / "etc"
    / "s6-overlay"
    / "scripts"
    / "enoceanmqtt-init"
)

BASHIO_STUBS = r"""
bashio::config.require() { return 0; }
bashio::config() {
  case "$1" in
    device_file) printf '%s' "$TEST_DEVICE_FILE" ;;
    enocean_tcp) printf '%s' "$TEST_ENOCEAN_TCP" ;;
    enocean_port) printf '%s' "$TEST_ENOCEAN_PORT" ;;
    logging.log_file) printf '%s' "$TEST_LOG_FILE" ;;
    mapping_files.mapping_file) printf '%s' "$TEST_MAPPING_FILE" ;;
    mapping_files.eep_file) printf '%s' "$TEST_EEP_FILE" ;;
    logging.debug) printf '%s' "$TEST_DEBUG" ;;
    logging.log_packets) printf '%s' "$TEST_LOG_PACKETS" ;;
    mqtt.host) printf '%s' "$TEST_MQTT_HOST" ;;
    mqtt.port) printf '%s' "$TEST_MQTT_PORT" ;;
    mqtt.user) printf '%s' "$TEST_MQTT_USER" ;;
    mqtt.pwd) printf '%s' "$TEST_MQTT_PASSWORD" ;;
    mqtt.prefix) printf '%s' "$TEST_MQTT_PREFIX" ;;
    mqtt.discovery_prefix) printf '%s' "$TEST_DISCOVERY_PREFIX" ;;
    mqtt.client_id) printf '%s' "$TEST_CLIENT_ID" ;;
    mqtt.keepalive) printf '%s' "$TEST_KEEPALIVE" ;;
  esac
}
bashio::config.is_empty() {
  [[ -z "$(bashio::config "$1")" ]]
}
bashio::services() {
  if [[ "$#" -eq 1 ]]; then
    [[ "$TEST_MQTT_SERVICE" == "true" ]] && printf 'mqtt'
  else
    case "$2" in
      host) printf '%s' "$TEST_SERVICE_HOST" ;;
      port) printf '%s' "$TEST_SERVICE_PORT" ;;
      username) printf '%s' "$TEST_SERVICE_USER" ;;
      password) printf '%s' "$TEST_SERVICE_PASSWORD" ;;
    esac
  fi
}
bashio::var.has_value() { [[ -n "$1" ]]; }
bashio::var.true() { [[ "$1" == "true" ]]; }
bashio::log.green() { printf '%s\n' "$*"; }
bashio::log.blue() { printf '%s\n' "$*"; }
bashio::log.debug() { printf '%s\n' "$*"; }
bashio::exit.nok() {
  printf '%s\n' "$*" >&2
  exit 1
}
source "$1"
"""


class EnOceanMqttInitTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.test_script = self.root / "enoceanmqtt-init"
        self.test_script.write_bytes(
            INIT_SCRIPT.read_bytes().replace(b"\r\n", b"\n")
        )
        self.device_file = self.root / "devices.conf"
        self.device_file.write_text("test-device\n", encoding="utf-8")
        self.config_file = self.root / "enoceanmqtt.conf"
        self.env = os.environ.copy()
        self.env.update(
            {
                "CONFIG_FILE": self.config_file.as_posix(),
                "DB_FILE": (self.root / "database.json").as_posix(),
                "TEST_DEVICE_FILE": self.device_file.as_posix(),
                "TEST_ENOCEAN_TCP": "tcp:enocean:4000",
                "TEST_ENOCEAN_PORT": "",
                "TEST_LOG_FILE": (self.root / "startup.log").as_posix(),
                "TEST_MAPPING_FILE": "",
                "TEST_EEP_FILE": "",
                "TEST_DEBUG": "false",
                "TEST_LOG_PACKETS": "false",
                "TEST_MQTT_HOST": "",
                "TEST_MQTT_PORT": "",
                "TEST_MQTT_USER": "",
                "TEST_MQTT_PASSWORD": "",
                "TEST_MQTT_PREFIX": "enoceanmqtt",
                "TEST_DISCOVERY_PREFIX": "homeassistant",
                "TEST_CLIENT_ID": "enocean_gateway",
                "TEST_KEEPALIVE": "60",
                "TEST_MQTT_SERVICE": "false",
                "TEST_SERVICE_HOST": "service-broker",
                "TEST_SERVICE_PORT": "1883",
                "TEST_SERVICE_USER": "service-user",
                "TEST_SERVICE_PASSWORD": "service-password",
            }
        )

    def run_init(self):
        script_path = Path(os.path.relpath(self.test_script, Path.cwd())).as_posix()
        command = BASHIO_STUBS.replace(
            'source "$1"', f"source '{script_path}'"
        )
        return subprocess.run(
            ["bash", "-c", command],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_discovers_mqtt_service_configuration(self):
        self.env["TEST_MQTT_SERVICE"] = "true"

        result = self.run_init()

        self.assertEqual(result.returncode, 0, result.stderr)
        config = self.config_file.read_text(encoding="utf-8")
        self.assertIn("mqtt_host             = service-broker", config)
        self.assertIn("mqtt_port             = 1883", config)
        self.assertIn("mqtt_user             = service-user", config)
        self.assertIn("mqtt_pwd              = service-password", config)

    def test_custom_mqtt_configuration_takes_precedence(self):
        self.env.update(
            {
                "TEST_MQTT_SERVICE": "true",
                "TEST_MQTT_HOST": "custom-broker",
                "TEST_MQTT_PORT": "2883",
                "TEST_MQTT_USER": "custom-user",
                "TEST_MQTT_PASSWORD": "custom-password",
            }
        )

        result = self.run_init()

        self.assertEqual(result.returncode, 0, result.stderr)
        config = self.config_file.read_text(encoding="utf-8")
        self.assertIn("mqtt_host             = custom-broker", config)
        self.assertIn("mqtt_user             = custom-user", config)
        self.assertNotIn("service-broker", config)

    def test_partial_custom_mqtt_configuration_does_not_fall_back(self):
        self.env.update(
            {
                "TEST_MQTT_SERVICE": "true",
                "TEST_MQTT_HOST": "custom-broker",
                "TEST_MQTT_USER": "custom-user",
            }
        )

        result = self.run_init()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn(
            "MQTT broker connection not fully configured", result.stderr
        )
        self.assertFalse(self.config_file.exists())
        self.assertNotIn("service-broker", result.stdout + result.stderr)

    def test_missing_device_and_eep_files_fail_startup(self):
        self.env["TEST_DEVICE_FILE"] = (
            self.root / "missing-devices.conf"
        ).as_posix()

        missing_device = self.run_init()

        self.assertNotEqual(missing_device.returncode, 0)
        self.assertIn("Device file not found", missing_device.stderr)

        self.env["TEST_DEVICE_FILE"] = self.device_file.as_posix()
        self.env["TEST_EEP_FILE"] = (self.root / "missing-EEP.xml").as_posix()
        self.env.update(
            {
                "TEST_MQTT_HOST": "custom-broker",
                "TEST_MQTT_PORT": "1883",
                "TEST_MQTT_USER": "custom-user",
                "TEST_MQTT_PASSWORD": "custom-password",
            }
        )

        missing_eep = self.run_init()

        self.assertNotEqual(missing_eep.returncode, 0)
        self.assertIn(
            "Custom EEP file not found",
            missing_eep.stdout + missing_eep.stderr,
        )

    def test_mqtt_credentials_are_redacted_from_startup_logs(self):
        username = "private-user"
        password = "private-password"
        self.env.update(
            {
                "TEST_MQTT_HOST": "custom-broker",
                "TEST_MQTT_USER": username,
                "TEST_MQTT_PASSWORD": password,
            }
        )

        result = self.run_init()
        logs = result.stdout + result.stderr

        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(username, logs)
        self.assertNotIn(password, logs)
        self.assertIn("mqtt_user = ******", logs)
        self.assertIn("mqtt_pwd  = ******", logs)


if __name__ == "__main__":
    unittest.main()
