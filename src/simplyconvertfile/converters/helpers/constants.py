SHELL_OPERATORS = ["|", "&&", "||", ";", ">", ">>", "<", "<<"]
CHAIN_OPERATOR = "&&"
REDIRECT_OPERATORS = frozenset({">", ">>", "<", "<<"})

SHELL_BUILTINS = frozenset({"cd", "export", "source", "alias"})

# Commands that are blocked from execution due to security risks.
# These are grouped by category for clarity and maintainability.
DANGEROUS_COMMANDS = {
    # Privilege escalation
    "sudo",
    "su",
    "pkexec",
    "doas",
    # File deletion / destruction
    "rm",
    "rmdir",
    "shred",
    "unlink",
    "truncate",
    # Disk / partition operations
    "dd",
    "mkfs",
    "fdisk",
    "parted",
    "wipefs",
    "blkdiscard",
    # System control
    "shutdown",
    "reboot",
    "poweroff",
    "halt",
    "init",
    "systemctl",
    # Network exfiltration
    "curl",
    "wget",
    "nc",
    "ncat",
    "netcat",
    "ssh",
    "scp",
    "rsync",
    "ftp",
    # Permission / ownership changes
    "chmod",
    "chown",
    "chgrp",
    # Shell code execution primitives
    "eval",
    "exec",
}

# Name of the ``Text.Security`` message that labels each dangerous command.
DANGEROUS_COMMAND_CATEGORY_NAMES = {
    "sudo": "CATEGORY_PRIVILEGE_ESCALATION",
    "su": "CATEGORY_PRIVILEGE_ESCALATION",
    "pkexec": "CATEGORY_PRIVILEGE_ESCALATION",
    "doas": "CATEGORY_PRIVILEGE_ESCALATION",
    "rm": "CATEGORY_FILE_DELETION",
    "rmdir": "CATEGORY_DIRECTORY_DELETION",
    "shred": "CATEGORY_FILE_DESTRUCTION",
    "unlink": "CATEGORY_FILE_DELETION",
    "truncate": "CATEGORY_FILE_TRUNCATION",
    "dd": "CATEGORY_RAW_DISK_OPERATION",
    "mkfs": "CATEGORY_FILESYSTEM_CREATION",
    "fdisk": "CATEGORY_DISK_PARTITIONING",
    "parted": "CATEGORY_DISK_PARTITIONING",
    "wipefs": "CATEGORY_FILESYSTEM_SIGNATURE_REMOVAL",
    "blkdiscard": "CATEGORY_BLOCK_DEVICE_DISCARD",
    "shutdown": "CATEGORY_SYSTEM_SHUTDOWN",
    "reboot": "CATEGORY_SYSTEM_REBOOT",
    "poweroff": "CATEGORY_SYSTEM_POWER_OFF",
    "halt": "CATEGORY_SYSTEM_HALT",
    "init": "CATEGORY_SYSTEM_INIT_CONTROL",
    "systemctl": "CATEGORY_SYSTEM_SERVICE_CONTROL",
    "curl": "CATEGORY_NETWORK_ACCESS",
    "wget": "CATEGORY_NETWORK_DOWNLOAD",
    "nc": "CATEGORY_NETWORK_CONNECTION",
    "ncat": "CATEGORY_NETWORK_CONNECTION",
    "netcat": "CATEGORY_NETWORK_CONNECTION",
    "ssh": "CATEGORY_REMOTE_SHELL_ACCESS",
    "scp": "CATEGORY_REMOTE_FILE_COPY",
    "rsync": "CATEGORY_REMOTE_FILE_SYNC",
    "ftp": "CATEGORY_FILE_TRANSFER",
    "chmod": "CATEGORY_PERMISSION_CHANGE",
    "chown": "CATEGORY_OWNERSHIP_CHANGE",
    "chgrp": "CATEGORY_GROUP_OWNERSHIP_CHANGE",
    "eval": "CATEGORY_SHELL_CODE_EXECUTION",
    "exec": "CATEGORY_SHELL_CODE_EXECUTION",
}
