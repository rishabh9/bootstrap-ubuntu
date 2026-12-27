# Workstation recovery

The November 2026 migration is complete. **Do not rerun the migration or
scripts 01–04 on the installed workstation.** The P310 holds Ubuntu and home.
The P510 was recreated as encrypted Btrfs storage for `/data`. Unlocking the
P310 comes first. The installed system then unlocks the P510 as `cryptdata`.

## If Ubuntu will not boot

1. If a boot update failed, keep the running system up until you verify a
   matching kernel and initramfs. Preserve the error and the last good pair.
   If already rebooting, try a known-good alternate Limine entry.
2. From a trusted live USB, identify the devices again with
   `lsblk -o NAME,MODEL,SERIAL,SIZE,FSTYPE,UUID,MOUNTPOINTS` and
   `ls -l /dev/disk/by-id/`. Confirm the P310 partition layout before proceeding.
   Stop on any mismatch. Historical reports may be stale.
3. For read-only inspection, replace the placeholder below with the verified
   P310 whole-disk ID. Partition 2 is the encrypted root and partition 1 is
   the EFI system partition (ESP).

```bash
P310=/dev/disk/by-id/REPLACE_WITH_VERIFIED_P310_ID
sudo cryptsetup open --readonly "${P310}-part2" recovery-root &&
sudo mkdir -p /mnt/recovery &&
sudo mount -o ro,nologreplay,subvol=@ /dev/mapper/recovery-root /mnt/recovery &&
sudo mount -o ro "${P310}-part1" /mnt/recovery/boot/efi
```

Inspect the installed `/boot`, ESP menus and, if retained,
`/mnt/recovery/root/ai-workstation-migration`. Check that the selected kernel,
initramfs and installed modules correspond to the same version. A root snapshot
does not include the ESP or sibling subvolumes. Keep compatible boot files with
each recovery snapshot. Older boot images may contain a secondary unlock key.
Keep them private and do not copy them to the unencrypted ESP.

When finished, unmount the ESP first, then root, then close the mapping.

```bash
sudo umount /mnt/recovery/boot/efi &&
sudo umount /mnt/recovery &&
sudo cryptsetup close recovery-root
```

## If /data does not unlock

Recover Ubuntu independently. Check the current P510 partition identity and
LUKS UUID against the installed `/etc/crypttab`, then check `/etc/fstab` and
key enrollment. If necessary, use the **current** P510 recovery passphrase
to open the verified partition read-only as `recovery-data`. Do not format it,
restore the previous crypttab wholesale, or embed the data key in initramfs.

**Never restore the old P510 header onto the recreated volume.** The migration
saved the replacement header as `p510-new.header`. Confirm that any backup
belongs to the current volume and accounts for later key changes. Never
overwrite a healthy header to repair a boot-file problem.

## Protect and verify recovery copies

- Keep independent file backups and protect both old and current headers.
  Old headers and keys may still unlock old data copies. Keep raw keys,
  headers, identifiers and recovery archives out of Git.
- The migration record reports that the password-encrypted USB copy of the
  new P510 header decrypted byte-for-byte to the original. This was not a
  damaged-header restore test. Keep its password separately.
- The private project archive contains unredacted machine information.
  Keep it on encrypted storage. From its private backup directory, run
  `sha256sum -c SHA256SUMS` and
  `sha256sum -c ai-workstation-incus-preflight-fix-2026-11-01.tar.gz.sha256`.
  Inspect each archive in a separate, new private directory. Never extract
  over the live system or run the archived migration scripts.
- The full archive predates later edits. The final redacted handover and
  historical tools remain in Git at `7d2796d80571249d3d85d95092035b7b95b4ec4e`.
  To locate the handover path, run `git ls-tree -r --name-only 7d2796d | grep '/HANDOVER.md$'`.
  The private archive also includes the pre-migration repository bundle.
  From the extracted recovery-backups directory, use
  `git clone bootstrap-ubuntu-before-migration.bundle bootstrap-ubuntu`
  to inspect that older checkout separately.
