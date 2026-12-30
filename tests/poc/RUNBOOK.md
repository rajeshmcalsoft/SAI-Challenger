# SAI-Challenger PoC runbook

Owner: Rajesh. Targets: saivs (sairedis), saivs-thrift (saithrift), saivpp (VPP). One shared VM, no switch hardware.

## 1. What this is

Pytest suite on top of SAI-Challenger. Level 1 (control plane) creates, reads, updates and removes SAI objects and
checks the answers; it runs on every target. Level 2 (data plane) sends packets with PTF and checks where they come
out; it runs only on saivpp with --traffic.

    test (pytest) -> SAI-Challenger library -> Redis -> syncd -> libSAI (saivs | saivpp) -> VPP -> veth ports <-> PTF

## 2. Prerequisites

| Need | Check |
|---|---|
| Ubuntu 22.04 or 24.04, 8 vCPUs | lsb_release -a; nproc |
| 16 GB RAM minimum, 32 GB safer | free -g; docker stats --no-stream |
| 60 GB free disk | df -h /var/lib/docker /home |
| Docker with privileged containers | docker run --rm --privileged hello-world |
| GitHub and Docker Hub access | git ls-remote https://github.com/opencomputeproject/SAI-Challenger.git; docker pull hello-world |

This PoC VM: Ubuntu 24.04.5 LTS, 4 vCPUs, 7 GB RAM, 64 GB free disk, Docker 29.1.3. That is below the
recommended 8 vCPUs and 16 GB, with saivs, saivs-thrift and saivpp all running and Track A runs on each, peak memory used was 4098 MB and the lowest available was 3845 MB of 7943 MB (measured 19 Oct, runs one after another).

## 3. Shared VM setup

One account per user, all in the docker group; shared copy in /opt/sai-poc; lock files in /opt/sai-poc/locks
(saivs.lock, saivpp.lock, saivs-thrift.lock, mode 666). Own clone per user in ~/SAI-Challenger; create
tests/poc/reports before the containers start, otherwise Docker creates the mount folder as root.
Facts of this VM:

- Users are in the docker group. /opt/sai-poc is owned by root:docker with the setgid bit (drwxrwsr-x).
- Lock files: /opt/sai-poc/locks/saivs.lock, saivpp.lock, saivs-thrift.lock (mode 666).
- Shared clone: /opt/sai-poc/SAI-Challenger. A user who is not its owner gets "detected dubious ownership" from git
  there; this does not affect run_poc.sh. To use git there anyway:
  git config --global --add safe.directory /opt/sai-poc/SAI-Challenger

One-time setup (plan commands, mentor with sudo):

    for u in <user1> <user2> <user3>; do sudo adduser --gecos "" $u; sudo usermod -aG docker $u; done
    sudo mkdir -p /opt/sai-poc/locks
    sudo chgrp -R docker /opt/sai-poc && sudo chmod -R 2775 /opt/sai-poc
    sudo touch /opt/sai-poc/locks/saivs.lock /opt/sai-poc/locks/saivpp.lock /opt/sai-poc/locks/saivs-thrift.lock
    sudo chmod 666 /opt/sai-poc/locks/*.lock
    cd /opt/sai-poc && git clone https://github.com/<team-fork>/SAI-Challenger.git
    cd SAI-Challenger && git submodule update --init

Own copy (each user):

    git clone https://github.com/<team-fork>/SAI-Challenger.git ~/SAI-Challenger
    cd ~/SAI-Challenger && git submodule update --init
    mkdir -p tests/poc/reports      # must exist before the containers start

## 4. Build and start

From /opt/sai-poc/SAI-Challenger, with M holding the three -v mounts (one tests/poc folder per user):

    ./build.sh -i standalone -o deb13
    ./run.sh -i standalone -o deb13 $M
    ./exec.sh --no-tty pip3 install /sai-challenger/common /sai-challenger
    ./run.sh -a vpp -t saivpp -p -o trixie $M
    ./exec.sh -a vpp -t saivpp --no-tty pip3 install /sai-challenger/common /sai-challenger
    ./run.sh -i standalone -s thrift -o deb13 $M          # saithrift, only one of saivs/saivs-thrift at a time if memory is tight
    ./exec.sh -s thrift --no-tty pip3 install /sai-challenger/common /sai-challenger

Options -p and -o must come before $M (run.sh treats everything after the first unknown option as Docker options).
Check mounts: ./exec.sh --no-tty ls /sai-challenger/tests | grep poc_
Stop: ./run.sh <same options> -c stop (post in the team chat first).
If the saivs build fails, run.sh falls back to the prebuilt image. If Docker Hub is blocked, saivpp can be built with
./build.sh -a vpp -t saivpp -o trixie (several hours).

## 4a. Log rotation in the containers

syncd and saiserver log to /var/log/syslog inside the containers, and every line also goes to /var/log/user.log.
The images rotate neither file: there is no cron, and the stock rsyslog rule signals rsyslogd through systemd, which
the containers do not have. By 4 Dec 2026 the two files had reached 14 GB across the three containers.

scripts/poc/logrotate_images.sh adds a small layer to each target image (files in scripts/poc/logrotate/). Every
10 minutes logrotate rotates a file above 200 MB and keeps two gzip copies (syslog.1.gz, syslog.2.gz). SAI, syncd,
saiserver and VPP do not change. The original image is kept as <image>-orig.

    scripts/poc/logrotate_images.sh status       # which images and containers have the layer
    scripts/poc/logrotate_images.sh build        # about 2 minutes per image; changes tags only, not running containers

A container gets the layer only when it is recreated. Post in the team chat first. Each command takes the target's
lock, so it waits for a running test and holds the next one back. From /opt/sai-poc/SAI-Challenger, with $M as in
section 4:

    flock /opt/sai-poc/locks/saivs.lock sh -c "docker stop sc-trident2-saivs-run &&
        ./run.sh -i standalone -o deb13 $M &&
        ./exec.sh --no-tty pip3 install /sai-challenger/common /sai-challenger"
    flock /opt/sai-poc/locks/saivpp.lock sh -c "docker stop sc-vpp-saivpp-run &&
        ./run.sh -a vpp -t saivpp -p -o trixie $M &&
        ./exec.sh -a vpp -t saivpp --no-tty pip3 install /sai-challenger/common /sai-challenger"
    flock /opt/sai-poc/locks/saivs-thrift.lock sh -c "docker stop sc-thrift-trident2-saivs-run &&
        ./run.sh -i standalone -s thrift -o deb13 $M &&
        ./exec.sh -s thrift --no-tty pip3 install /sai-challenger/common /sai-challenger"

Then check: logrotate_images.sh status shows "log rotation yes" for each container, and
./exec.sh <target options> --no-tty supervisorctl status shows sai-poc-logrotate RUNNING. Run each profile once
through run_poc.sh and compare with the last results. Recreating also deletes the old logs; copy out anything you
need first (docker cp <container>:/var/log/syslog .).

To undo: logrotate_images.sh rollback, then recreate the containers the same way.

- ./build.sh, or run.sh pulling an image that is missing, makes an image without the layer. logrotate_images.sh
  status shows it; build again (it says when <image>-orig must be re-tagged first).
- In a log flood, 200 MB is under an hour of history. Copy the syslog out soon after a failure you want to keep;
  older lines are in syslog.1.gz and syslog.2.gz (zgrep).

## 5. Target profiles

tests/poc/targets/<name>.json holds the testbed, exec options, lock name, usable ports, traffic filters and
expected_gaps.

Test data is separate. Values a test chooses (VLAN IDs, MACs, packet addresses) live in
tests/poc/data/<track>.json (for example data/l2.json) and are read with lib/data.py at import time.
Values the SAI spec defines (status codes, invalid IDs) stay in the test code. Target deviations go only in
the target profile.

Fields (all read by tests/poc/conftest.py or scripts/poc/run_poc.sh):

| Field | Read by | Meaning |
|---|---|---|
| name | humans | label of the profile (the file name is what selects it) |
| testbed | run_poc.sh | passed to pytest as --testbed=<value> |
| exec_args | run_poc.sh | options for exec.sh that pick the container, for example -a vpp -t saivpp |
| lock | run_poc.sh | lock file /opt/sai-poc/locks/<lock>.lock taken with flock for the whole run |
| ports | conftest.py (poc_ports) | usable port indices; poc_ports(n) returns the first n and skips the test if fewer |
| traffic_filters | conftest.py | list of frame filters; "mld" turns the MLD filter on when --mld-filter is auto |
| expected_gaps | conftest.py | test name to reason; a named test that fails as predicted is reported PASSED (reason kept in the XML property `known_gap`), except ACL and counter tests, which the XML, HTML and UI show as an expected gap with the reason; one that starts to pass is reported FAILED |

Profile in use for saivpp:

    {
      "name": "saivpp",
      "testbed": "saivpp_standalone",
      "exec_args": ["-a", "vpp", "-t", "saivpp"],
      "lock": "saivpp",
      "ports": [0, 1, 2, 3, 4, 5, 6, 7],
      "traffic_filters": ["mld"],
      "expected_gaps": {
        "test_poc_l3_vrf_default_admin_state": "Get of a never-set virtual router attribute returns SAI_STATUS_ITEM_NOT_FOUND",
        "test_poc_l2_vlan_invalid_id_rejected[0]": "Target accepts VLAN ID 0",
        "test_poc_l2_vlan_invalid_id_rejected[4095]": "Target accepts VLAN ID 4095",
        "test_poc_l2_vlan_invalid_id_rejected[4096]": "Target accepts VLAN ID 4096",
        "test_poc_l2_vlan_duplicate_rejected": "Duplicate VLAN returns INVALID_PARAMETER, expected ITEM_ALREADY_EXISTS"
      }
    }

## 6. Running tests

    scripts/poc/run_poc.sh <profile> <tests> [pytest options]
    scripts/poc/run_poc.sh saivs poc_$(whoami)
    scripts/poc/run_poc.sh saivpp poc_$(whoami) --traffic
    scripts/poc/run_poc.sh saivs-thrift poc_$(whoami)

Every run takes the profile's lock, runs inside the right container, and writes tests/poc/reports/<profile>-<time>.html
and .xml (JUnit). Never run pytest in a container directly. Keep long runs in tmux.

Every run also writes a test log of what really happened (tests/poc/lib/testlog.py; no test file needs anything):

| File | What |
|---|---|
| `<profile>-<time>/<profile>-<mmdd-hhmm>_<NN>_<test>.log` | one plain-text log per test, NN in run order: result, the docstring, why it did not pass (if so), the test bed, setup, test body, cleanup and every check |
| `<profile>-<time>/<profile>-<mmdd-hhmm>_index.log` | run header (commit, versions) and one line per test: result, time, why |
| `<profile>-<time>/<profile>-<mmdd-hhmm>_<NN>_<test>.pcap` | traffic tests: the frames on the captured ports (section 8) |
| `<profile>-<time>.events.jsonl` | the raw events, one JSON object per line; the logs and the .rec are rendered from it |
| `<profile>-<time>.rec` | every SAI call in sairedis.rec grammar, with the exact SAI names and `#|START`/`#|END` test markers (for reading; replaying it with npu.apply_rec is not tested) |
| `<profile>-<time>.html` | each test row also has a "Test log" block, the same text as its .log |

Reading a test's log:
- TEST BODY is split by what the code was doing: Configure (entering a tests/poc/lib context manager such as
  `l2.vlan_member`), Send and check, Test steps or Check (lines of the test itself), and Undo (leaving the with
  block). Under each: the lib helper call, the `npu.*` functions it called with their result, and
  "(SAI: 3 get, 1 remove)" when one npu function made several SAI calls. Times are wall-clock, as in the .rec.
- Attribute and enum names are short (`VLAN_ID`, `UNTAGGED`, `ok`); the .rec has the exact SAI names. Objects are
  named switch, port[i], bp[i] and default_vlan (from the switch init) and TYPE#n for what the test creates; the OID
  is shown once, when the object is created.
- SETUP shows, in every file, the switch init the test ran on: it runs once per run, and again after a failed test.
- CLEANUP: objects created and removed, objects that existed before and were re-created (they get new OIDs), anything
  left behind, the pcap, and lines the test printed.

How it is captured: SAI calls at the SAI client (what the test asked and what the target answered); `npu.*` functions
at the npu object, with where each call came from (the test line and the tests/poc/lib helpers on the call stack);
checks from pytest's assertion pass hook (run_poc.sh passes `-o enable_assertion_pass_hook=true`) and from the ptf
`verify_*` functions; packets from the PTF dataplane. The .rec and .jsonl keep every call. A test without a docstring
shows the first line of its file's docstring instead: add one of up to 3 lines (what is configured, what is sent or
called, what must pass).

    python3 -I tests/poc/lib/testlog_render.py tests/poc/reports/<run>.events.jsonl   # re-render a run's logs
    scripts/poc/run_poc.sh saivs poc_$(whoami) -p no:poc_testlog                    # one run without the test log

A run stopped early leaves no .xml or .html: the PTF dataplane (upstream) restores the default SIGINT action, so
an interrupt ends pytest at once. The .events.jsonl is written as the run goes. When pytest stops but run_poc.sh
does not (for example pytest killed inside the container), run_poc.sh renders the logs and .rec from it on
the host. After Ctrl-C in the terminal, run_poc.sh stops too: re-render by hand with the command above. The test that
was running shows as "Interrupted", with the phases it finished. Needs Python 3.10+ and pytest 7.4+ (the containers
have Python 3.13 and pytest 9.1).

`-p no:poc_testlog` stops the recording (pcaps then go to tests/poc/reports/<test>.pcap, as before). Two side
effects stay in every run, and neither changes a result:
asserts in tests/poc/lib helpers are rewritten by pytest (their failure messages now show values), and
`-o enable_assertion_pass_hook=true` is set. ACL helpers are loaded as top-level `lib` by test_poc_acl.py and
test_acl_drop_exp.py, so asserts inside lib/acl.py do not appear as checks (asserts in the test files do).

Not captured: syncd and vendor SAI library logs inside the container. A SAI call whose client returns no status
(e.g. flush_fdb_entries on saivs-thrift) is shown as "(no status returned by the client)".

## 7. MLD filter

On saivpp, VPP itself sends IPv6 multicast listener frames (MLD) on its ports. They would break exact-match packet
checks. The profile lists an mld filter that removes only those frames; every other unexpected frame still fails the
test. The report header shows "mld filter: on|off".

Switch it off for diagnosis (or force it on) with --mld-filter=on|off|auto (default auto = follow the profile):

    scripts/poc/run_poc.sh saivpp poc_$(whoami)/test_poc_l2_traffic.py --traffic --mld-filter off

What it does: the filter makes every PTF poll skip IPv6 MLD messages (ICMPv6 types 130, 131, 132 and 143).
Example of the stray frame seen on saivpp: destination 33:33:00:00:00:16 (all MLDv2 routers), ethertype 0x86DD,
ICMPv6 type 143 (MLDv2 listener report) from the VPP host side. Upstream tests do not load the filter, so
test_l2_basic.py on saivpp is flaky (0 to 5 failures of 7 over 18 runs, 5 to 11 Oct).

## 8. Packet capture

Traffic tests use the pcap_capture fixture: a scapy sniffer on veth1, veth2 and veth3 writes
tests/poc/reports/<profile>-<time>/<profile>-<mmdd-hhmm>_<NN>_<test>.pcap (one folder per run, next to the test's .log; with `-p no:poc_testlog`, tests/poc/reports/<test>.pcap). View with: tcpdump -nn -e -r <file>; in Wireshark filter on vlan.id == <vlan_id from tests/poc/data/l2.json> (20 by default).

## 8a. Test parameters

Ports, VLAN, MACs, IPs, TCP ports, priorities, packet counts, counter names and ACL defaults of the ACL and counter
tests live in `tests/poc/data/ACL.json` (read through `lib/params.py`). Edit the JSON, not the `.py` files.
`POC_PARAMS=<file>` selects another file. `test_acl_drop_exp.py` still lets `acl_exp_config.json` and `ACL_*`
environment variables override the `acl_exp` section.

### ACL scenario tests (test_poc_acl.py)

Each class below is a chain of steps that share state (same structure as `TestPocAclDrop`). L2 setup and the
no-ACL control check are done by the `l2_start` fixture in the first step of a class, so they are not tests
and never show up as SKIPPED. Values come from `acl.scenarios` in `data/ACL.json`.

| Class | What it checks |
|---|---|
| `test_poc_acl_single_action[DROP\|FORWARD\|EMPTY]` | one ACL table on the ingress port: one entry per listed TCP port with the same action (none for EMPTY); FORWARD and EMPTY must pass, DROP must drop; after removal all ports pass; the unlisted port is printed only |
| `TestPocAclHierarchy` (`test_poc_acl_hierarchy_01` to `_09`, one result line per step) | port > table group > 2 tables (5 mixed DROP/FORWARD entries each: TCP/80,81 and TCP/82,83) > (action, priority); steps: create 2 tables, create entries, create group, group not bound (nothing filtered), bound to port 0 (forward filtered, reverse passes), bound to port 1 as well (both directions filtered), unbind and remove the ACL objects (everything passes), teardown. Highest priority wins per TCP port |
| `TestPocAclTwoTableGroup` (`test_poc_acl_two_table_group_01` to `_08`, one result line per step) | 2 tables, one entry each on TCP/80 (T1 DROP prio 200, T2 FORWARD prio 100), both tables in one group bound to port 0; steps: create tables, create entries, create group with both tables, bind group, traffic (TCP/80 follows the entry in the table with the higher member priority, here T2 FORWARD; the entry priorities point the other way; control port 81 passes), unbind and remove the ACL objects, traffic (everything passes), teardown. Cross-table priority in a PARALLEL group is not defined in the docs; a target that differs goes in `expected_gaps` |
| `TestPocAclTwoTableMixed` (`test_poc_acl_two_table_mixed_01` to `_08`, one result line per step) | 2 tables, each with a DROP and a FORWARD entry on TCP/80 (T1 DROP 200 / FORWARD 100, T2 DROP 180 / FORWARD 250), both tables in one group bound to port 0; steps: create tables, create entries, create group with both tables, bind group, traffic 5a (TCP/80 follows the winning entry of the table with the higher member priority, here T2 FORWARD; control port 81 passes), traffic 5b (the FORWARD 250 entry of T2 is removed, T2 DROP 180 now wins, TCP/80 must be dropped; control passes), unbind and remove the ACL objects, traffic (everything passes), teardown. Cross-table priority in a PARALLEL group is not defined in the docs; a target that differs goes in `expected_gaps` |
| `test_poc_acl_neg_*` (traffic) | negative traffic: a DROP packet is not received; an unbound DROP table does not filter; an unmatched TCP port arrives |
| `test_poc_acl_neg_entry_on_removed_table_rejected` (control plane) | creating an entry in a removed table is refused with an error status; "no answer" fails the test |

The control-plane negative test needs no traffic. Docs available to this project do not define the result of an empty
table or of conflicting actions in two tables of one group; those lines are `info only`.

## 9. Expected gaps

A deviation from the SAI specification is not hidden: the test stays and is listed in expected_gaps in the profile
with a reason. The test is then reported as xfail (strict: if it starts to pass, the run fails and the gap is removed).
By design, the terminal prints an xfail as PASSED (pytest_report_teststatus in conftest.py), so the terminal
summary counts it as passed. The XML and HTML reports still record it as xfail with the reason; count gaps from those.
A "[" in a pattern is literal, so test_poc_l2_vlan_invalid_id_rejected[4095] matches that exact test id.
Add one: python3 add_gap.py <profile> '<test name>' '<reason>'.

Current Track A table (regenerate with python3 gap_table.py before delivery; saivs-thrift evidence appears after
that profile has been run):

| Gap | Target | Test | What the target does (profile reason) | Expected | Evidence |
|---|---|---|---|---|---|
| Duplicate VLAN returns INVALID_PARAMETER | saivpp | `test_poc_l2_vlan_duplicate_rejected` | Duplicate VLAN returns INVALID_PARAMETER, expected ITEM_ALREADY_EXISTS | SAI_STATUS_ITEM_ALREADY_EXISTS | saivpp-1019-105927.xml (xfail) |
| Duplicate VLAN returns INVALID_PARAMETER | saivs | `test_poc_l2_vlan_duplicate_rejected` | Duplicate VLAN returns INVALID_PARAMETER, expected ITEM_ALREADY_EXISTS | SAI_STATUS_ITEM_ALREADY_EXISTS | saivs-1019-110512.xml (xfail) |
| Duplicate VLAN returns INVALID_PARAMETER | saivs-thrift | `test_poc_l2_vlan_duplicate_rejected` | Duplicate VLAN returns INVALID_PARAMETER, expected ITEM_ALREADY_EXISTS | SAI_STATUS_ITEM_ALREADY_EXISTS | no report yet (-) |
| Target accepts VLAN ID 0 | saivpp | `test_poc_l2_vlan_invalid_id_rejected[0]` | Target accepts VLAN ID 0 | rejected (non-success status) | saivpp-1019-105927.xml (xfail) |
| Target accepts VLAN ID 0 | saivs | `test_poc_l2_vlan_invalid_id_rejected[0]` | Target accepts VLAN ID 0 | rejected (non-success status) | saivs-1019-110512.xml (xfail) |
| Target accepts VLAN ID 0 | saivs-thrift | `test_poc_l2_vlan_invalid_id_rejected[0]` | Target accepts VLAN ID 0 | rejected (non-success status) | no report yet (-) |
| Target accepts VLAN ID 4095 | saivpp | `test_poc_l2_vlan_invalid_id_rejected[4095]` | Target accepts VLAN ID 4095 | rejected (non-success status) | saivpp-1019-105927.xml (xfail) |
| Target accepts VLAN ID 4095 | saivs | `test_poc_l2_vlan_invalid_id_rejected[4095]` | Target accepts VLAN ID 4095 | rejected (non-success status) | saivs-1019-110512.xml (xfail) |
| Target accepts VLAN ID 4095 | saivs-thrift | `test_poc_l2_vlan_invalid_id_rejected[4095]` | Target accepts VLAN ID 4095 | rejected (non-success status) | no report yet (-) |
| Target accepts VLAN ID 4096 | saivpp | `test_poc_l2_vlan_invalid_id_rejected[4096]` | Target accepts VLAN ID 4096 | rejected (non-success status) | saivpp-1019-105927.xml (xfail) |
| Target accepts VLAN ID 4096 | saivs | `test_poc_l2_vlan_invalid_id_rejected[4096]` | Target accepts VLAN ID 4096 | rejected (non-success status) | saivs-1019-110512.xml (xfail) |
| Target accepts VLAN ID 4096 | saivs-thrift | `test_poc_l2_vlan_invalid_id_rejected[4096]` | Target accepts VLAN ID 4096 | rejected (non-success status) | no report yet (-) |

## 10. Troubleshooting FAQ

| Symptom | Cause | Fix |
|---|---|---|
| next run fails with "already exists" | an earlier test left objects on the switch | post in chat; the container owner restarts it; find the missing cleanup |
| packets do not arrive on saivpp | VPP interfaces or lcp down | supervisorctl status; vppctl show interface; vppctl show lcp (look, do not change) |
| a test sees an extra IPv6 frame | MLD filter off, or a new frame type | check the header; extend traffic_filters only for frames the target generates |
| mount folder owned by root | folder did not exist before run.sh | create it first, restart the container |
| Docker Hub blocked | network policy | build the image locally (several hours) |
| saivs build fails | build environment | run.sh uses the prebuilt image; note the build error |
| report folder not writable | files created as root in the container | run_poc.sh chowns the folder at the end; chown manually if a run was killed |
| run waits "for the lock" | someone else is running | wait; do not kill their run |
| pcap file missing | the test did not finish or capture is off | rerun the single test with --traffic |
| no test logs after a run | the run was killed before the end | re-render them from the .events.jsonl (section 6) |
| test log shows no `assert ... PASS` lines | `-o enable_assertion_pass_hook=true` missing (pytest run outside run_poc.sh), or an old pytest-rewritten .pyc under tests/poc that run_poc.sh could not delete (root-owned) | use run_poc.sh; `find tests/poc -name '*-pytest-*.pyc'` and remove what it lists |
| exec.sh prints "exit code 3" after supervisorctl status | one-shot jobs (dependent-startup, vpp-veth-creator, veth-creator) are EXITED by design | normal; only a long-running process not RUNNING is a problem |
| test_l2_basic.py on saivpp fails with a 33:33:... frame | MLD stray frame; upstream tests do not load the PoC filter | use the PoC tests, which filter MLD |
| exec.sh mangles a quoted argument (sh -c '...') | exec.sh wraps the command in its own bash -c | run the pipe on the host: ./exec.sh ... cmd 2>&1 \| grep ... |
| pcap is only a few hundred bytes | it comes from a failed run (the test stopped at the first check) | rerun the test cleanly and take the pcap from that run |
| a test passes but the run fails with XPASS(strict) | a gap is listed for a test that now passes | remove the gap from the profile |
| fixture error 'function' object is not subscriptable on poc_ports | poc_ports is a factory | use poc_ports(n), not poc_ports[0] |
| git: detected dubious ownership in /opt/sai-poc/SAI-Challenger | repo is owned by another user | git config --global --add safe.directory /opt/sai-poc/SAI-Challenger |
| older lines missing from /var/log/syslog in a container | rotated above 200 MB (section 4a) | zgrep in /var/log/syslog.1.gz and syslog.2.gz; copy evidence out soon after a failure |

## 11. Adding a new vendor libSAI

Follows the SAI-Challenger porting guide plus these PoC steps:

1. Create the target folder npu/<vendor>/<asic>/<target>/ with the Dockerfile and syncd or saiserver configuration, as
   described in the porting guide.
2. Create a testbed file in testbeds/ that maps the platform ports to the dataplane (veth, NIC or traffic generator).
3. Create tests/poc/targets/<name>.json with the testbed, exec options, lock name and usable ports; leave
   expected_gaps empty.
4. Run the upstream baseline (test_l2_basic.py), then the PoC Level 1 suite through run_poc.sh.
5. Record every confirmed deviation from the SAI specification in expected_gaps with its reason; correct any failure
   caused by the test itself.
6. Run the Level 2 traffic tests if the target forwards packets; add traffic_filters only for frames the target itself
   generates.

Hardware targets additionally need SAI-Challenger client-server mode, physical ports and a traffic source (PTF on
network interfaces, or snappi/ixia-c), as described in the client-server mode guide.
