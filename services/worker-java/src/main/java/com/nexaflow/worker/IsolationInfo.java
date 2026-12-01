package com.nexaflow.worker;

import java.io.IOException;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.NetworkInterface;
import java.net.Socket;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** The worker's own view of its confinement, reported on GET /v1/control/info. */
final class IsolationInfo {
    private IsolationInfo() {}

    static Map<String, Object> collect(String worker) {
        Map<String, String> status = procStatus();
        Map<String, Object> info = new LinkedHashMap<>();
        info.put("worker", worker);
        info.put("runtime", "Java " + System.getProperty("java.version") + " (" + System.getProperty("java.vm.name") + ")");
        info.put("uid", firstNumber(status.get("Uid")));
        info.put("gid", firstNumber(status.get("Gid")));
        info.put("read_only_root", readOnlyRoot());
        info.put("cap_eff", status.getOrDefault("CapEff", "unknown"));
        info.put("no_new_privs", "1".equals(status.get("NoNewPrivs")));
        info.put("seccomp", status.getOrDefault("Seccomp", "unknown"));
        info.put("pids_max", read("/sys/fs/cgroup/pids.max"));
        info.put("memory_max", read("/sys/fs/cgroup/memory.max"));
        info.put("cpu_max", read("/sys/fs/cgroup/cpu.max"));
        info.put("docker_socket", Files.exists(Path.of("/var/run/docker.sock")) || Files.exists(Path.of("/run/docker.sock")));
        info.put("internet_reachable", tcp("1.1.1.1", 443, 1500));
        info.put("metadata_reachable", tcp("169.254.169.254", 80, 1500));
        info.put("host_reachable", hostReachable());
        info.put("external_dns", resolves("example.com"));
        return info;
    }

    private static Map<String, String> procStatus() {
        Map<String, String> fields = new LinkedHashMap<>();
        try {
            for (String line : Files.readAllLines(Path.of("/proc/self/status"))) {
                int colon = line.indexOf(':');
                if (colon > 0) {
                    fields.put(line.substring(0, colon), line.substring(colon + 1).trim());
                }
            }
        } catch (IOException ignored) {
            // not on Linux
        }
        return fields;
    }

    private static Object firstNumber(String value) {
        if (value == null) {
            return null;
        }
        try {
            return Integer.parseInt(value.split("\\s+")[0]);
        } catch (NumberFormatException e) {
            return value;
        }
    }

    private static boolean readOnlyRoot() {
        Path probe = Path.of("/.nexaflow-write-probe");
        try {
            Files.writeString(probe, "x");
            Files.deleteIfExists(probe);
            return false;
        } catch (IOException e) {
            return true;
        }
    }

    private static String read(String path) {
        try {
            return Files.readString(Path.of(path)).trim();
        } catch (IOException e) {
            return "unknown";
        }
    }

    static boolean tcp(String host, int port, int timeoutMs) {
        try (Socket socket = new Socket()) {
            socket.connect(new InetSocketAddress(host, port), timeoutMs);
            return true;
        } catch (IOException e) {
            return false;
        }
    }

    private static boolean hostReachable() {
        try {
            for (NetworkInterface nif : Collections.list(NetworkInterface.getNetworkInterfaces())) {
                if (nif.isLoopback() || !nif.isUp()) {
                    continue;
                }
                for (InetAddress address : Collections.list(nif.getInetAddresses())) {
                    if (address instanceof Inet4Address) {
                        byte[] b = address.getAddress();
                        String gateway = (b[0] & 0xff) + "." + (b[1] & 0xff) + "." + (b[2] & 0xff) + ".1";
                        for (int port : List.of(22, 80, 8580, 8590)) {
                            if (tcp(gateway, port, 700)) {
                                return true;
                            }
                        }
                    }
                }
            }
        } catch (IOException ignored) {
            // no interfaces
        }
        return false;
    }

    private static boolean resolves(String name) {
        try {
            InetAddress.getByName(name);
            return true;
        } catch (IOException e) {
            return false;
        }
    }
}
