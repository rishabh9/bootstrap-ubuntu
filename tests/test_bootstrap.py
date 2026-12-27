import pathlib, subprocess, unittest
ROOT=pathlib.Path(__file__).resolve().parents[1]
class BootstrapTests(unittest.TestCase):
    def test_configuration_can_be_loaded_without_disks(self):
        p=subprocess.run(['bash','-c','source scripts/00-config.sh; printf "%s/%s" "$UBUNTU_RELEASE" "$DATA_MAPPER"'],cwd=ROOT,text=True,capture_output=True)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout,'resolute/cryptdata')
    def shell(self, script, **env):
        return subprocess.run(
            ['bash', '-euc', 'source scripts/00-config.sh\n'
             'source maintenance/update-limine\n' + script],
            cwd=ROOT, env={'PATH': '/usr/bin:/bin', **env},
            stdin=subprocess.DEVNULL, text=True, capture_output=True, timeout=10)

    def test_install_guard(self):
        guard = 'require_root() { exit 90; }; resolve_disks() { exit 91; }; require_fresh_install'
        for env in ({}, {'FRESH_INSTALL': ''}, {'FRESH_INSTALL': 'YES'}):
            p = self.shell(guard, **env)
            self.assertEqual(p.returncode, 1, p.stderr)
            self.assertIn('FRESH_INSTALL', p.stderr)
        self.assertEqual(self.shell(guard, FRESH_INSTALL='ERASE_BOTH_DISKS').returncode, 90)

    def test_partition_entry_requires_opt_in_before_disk_operations(self):
        lines = (ROOT / 'scripts/01-partition-and-encrypt.sh').read_text().splitlines()
        commands = [line.strip() for line in lines if line.strip() and not line.lstrip().startswith('#')]
        # Permit only the shell setup and config load before the guard.
        self.assertEqual(commands[:4], [
            'set -euo pipefail',
            'SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"',
            'source "$SCRIPT_DIR/00-config.sh"',
            'require_fresh_install',
        ])

    def test_archive(self):
        script = r'''
            scratch=$(mktemp -d)
            trap 'rm -rf -- "$scratch"' EXIT
            export TMPDIR="$scratch/unavailable"
            lsinitramfs() { [[ $TMPDIR == "$scratch"/initramfs-check.* ]] && echo "$mock_listing"; }
            unmkinitramfs() {
                [[ $2 == "$TMPDIR" ]] || return 1
                for dir in $layouts; do
                    mkdir -p "$2/$dir/cryptroot"
                    printf '%s\n' "$tab" > "$2/$dir/cryptroot/crypttab"
                done
            }
            status=0
            verify_initramfs fake abc "$scratch" || status=$?
            [[ -z $(ls -A "$scratch") ]] || exit 99
            exit "$status"
        '''
        valid = 'cryptroot UUID=abc none luks'
        def check(tab, listing='cryptroot/crypttab', layouts='main'):
            result = self.shell(script, tab=tab, mock_listing=listing, layouts=layouts)
            self.assertNotEqual(result.returncode, 99, 'Scratch directory left behind')
            return result
        for layouts in ('main', '.'):
            p = check(valid, layouts=layouts)
            self.assertEqual(p.returncode, 0, p.stderr)
        for layouts in ('', 'main .', 'early', 'main early'):
            with self.subTest(layouts=layouts):
                self.assertNotEqual(check(valid, layouts=layouts).returncode, 0)
        for tab in ('', '# comment', 'other UUID=abc none luks',
                    'cryptroot UUID=def none luks', 'cryptroot UUID=abc /key luks',
                    valid + '\n' + valid, valid + '\ncryptdata UUID=def none luks'):
            with self.subTest(tab=tab):
                self.assertNotEqual(check(tab).returncode, 0)
        for key in ('luks-data-keyfile', 'luks-incus-keyfile'):
            p = check(valid, 'cryptroot/crypttab\netc/' + key)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn('Secondary key found', p.stderr)

    def test_target_root(self):
        script = '''
            findmnt() {
                case "$2" in
                    SOURCE) [[ $4 == "$fs" ]] && echo "$dev" ;;
                    FSROOT) echo "$subvol" ;;
                    *) return 1 ;;
                esac
            }
            readlink() {
                case "$2" in
                    /dev/mapper/cryptroot|/dev/dm-0) echo /dev/dm-0 ;;
                    *) echo /dev/dm-1 ;;
                esac
            }
            ROOT_PART=/dev/mock-root-partition
            cryptsetup() {
                [[ $1 == isLuks && $2 == /dev/mock-root-partition && ${luks:-yes} == yes ]]
            }
            verify_target_root
        '''
        for dev, subvol, fs, ok in [
            ('cryptroot', '/@', 'btrfs', True), ('/dev/dm-0', '/@', 'btrfs', True),
            ('cryptroot-old', '/@', 'btrfs', False), ('cryptroot', '/@home', 'btrfs', False),
            ('cryptroot', '/', 'btrfs', False), ('cryptroot', '/@', 'ext4', False),
        ]:
            with self.subTest(dev=dev, subvol=subvol, fs=fs):
                path = dev if dev.startswith('/') else '/dev/mapper/' + dev
                p = self.shell(script, dev=f'{path}[{subvol}]', subvol=subvol, fs=fs)
                self.assertEqual(p.returncode == 0, ok, p.stderr)

        p = self.shell(script, dev='/dev/dm-0[/@]', subvol='/@', fs='btrfs', luks='no')
        self.assertNotEqual(p.returncode, 0)
        self.assertIn('LUKS', p.stderr)

    def test_generation_reuse(self):
        p = self.shell(r'''
            set -o pipefail
            tmp=$(mktemp -d)
            trap 'rm -rf -- "$tmp"' EXIT
            ESP=$tmp/esp
            BOOT=$tmp/boot
            mkdir "$ESP" "$BOOT"
            verify_initramfs() { echo "$1 $2" >> "$tmp/checks"; }
            sync() { :; }
            df() { echo 50000000; }
            for version in 1 2; do
                echo "kernel $version" > "$BOOT/vmlinuz-$version"
                echo "image $version" > "$BOOT/initrd.img-$version"
            done
            update_generation abc 1
            current=$ESP/limine-generations/current
            first=$(cat "$current")
            [[ $(cat "$tmp/checks") == "$BOOT/initrd.img-1 abc" ]]
            for slot in 0 1; do
                cmp "$BOOT/initrd.img-1" "$ESP/limine-generations/$first/initrd-$slot"
            done

            # Only menu-sized writes fit. No generation staging is possible.
            df() { echo 0; }
            cp "$ESP/limine.conf" "$tmp/expected"
            custom=$ESP/EFI/limine/limine.conf
            sed 's/timeout: 5/timeout: 10/; s/quiet splash/quiet debug/' "$tmp/expected" > "$custom"
            cp "$custom" "$tmp/custom"
            update_generation abc 1
            cmp "$tmp/custom" "$custom"
            rm "$ESP/EFI/BOOT/limine.conf"
            echo truncated > "$ESP/limine.conf"
            update_generation abc 1
            [[ $(cat "$current") == "$first" ]]
            cmp "$tmp/custom" "$custom"
            for menu in "$ESP/limine.conf" "$ESP/EFI/BOOT/limine.conf"; do
                cmp "$tmp/expected" "$menu"
            done
            test -f "$ESP/EFI/BOOT/limine.conf"
            [[ $(find "$ESP/limine-generations" -name 'boot.*' | wc -l) == 1 ]]

            df() { echo 50000000; }
            : > "$tmp/checks"
            update_generation abc 2 1
            [[ $(cat "$current") != "$first" ]]
            printf '%s abc\n' "$BOOT/initrd.img-2" "$BOOT/initrd.img-1" | cmp - "$tmp/checks"
        ''')
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_generation_name(self):
        p = self.shell(r'''
            ESP=$(mktemp -d)
            trap 'rm -rf -- "$ESP"' EXIT
            BOOT=$ESP
            versions=(stale stale)
            cmp() { [[ $2 == "$BOOT/vmlinuz-1" || $2 == "$BOOT/initrd.img-1" ]]; }
            mkdir -p "$ESP/limine-generations"/boot.{A1b2C3,AAAA,1234567}
            for name in boot.AAAA boot.1234567 boot.AAAA/../boot.A1b2C3; do
                if generation_matches "$name" 1 1; then exit 1; fi
            done
            generation_matches boot.A1b2C3 1 1
        ''')
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_menus(self):
        p = self.shell(r'''
            set -o pipefail
            ESP=$(mktemp -d)
            trap 'rm -rf -- "$ESP"' EXIT
            versions=(stale stale)
            relative=/limine-generations/boot.test
            render_menu "$relative" 6.18 6.17 > "$ESP/expected"
            grep -Fxq '/Ubuntu (6.18)' "$ESP/expected"
            grep -Fxq '/Ubuntu (previous installed kernel 6.17)' "$ESP/expected"
            menu_matches "$ESP/expected" "$relative"
            for edit in '/kernel-0/!d' 's/initrd-1/initrd-0/' 's/kernel-1/kernel-0/' \
                        '/PROTOCOL/d' '/CMDLINE/d' 's/cryptroot/wrong/' 's/subvol=@/subvol=@home/' \
                        's/boot.test/boot.old/' '/^\/Ubuntu (previous/d'; do
                sed "$edit" "$ESP/expected" > "$ESP/menu"
                if menu_matches "$ESP/menu" "$relative"; then echo "$edit" >&2; exit 11; fi
            done
        ''')
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_no_incus_in_active_installation_scripts(self):
        for p in (ROOT/'scripts').glob('*.sh'):
            self.assertNotIn('INCUS_',p.read_text(),p.name)
    def test_key_never_embedded_by_system_configuration(self):
        s=(ROOT/'scripts/03-configure-system.sh').read_text()
        self.assertNotIn('${DESTDIR}/etc/luks-',s)
        self.assertIn('verify_initramfs "$image" "$ROOT_PART_UUID" "$TARGET/root"', s)
if __name__=='__main__': unittest.main()
