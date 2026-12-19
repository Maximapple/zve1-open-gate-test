/* Per-target verified offsets for ZV-E1 (Ver. 2.02).
 * libInfraMediaCommon.so SHA-256: 7d1f4a6e007ba258739154c369e0d309d7993038dad01f9e08dabd2699e616f8
 * libInfraMediaConfig.so SHA-256: 756aa62554f970b7fbfd609d2a53008a3ecc80c608a98ef778baa399efcbebaf
 * Cross-checked against ArcaneLantern/zve1-open-gate-test#19 (mcmn_drv_scsi_open @ 0x3ef78).
 */
#pragma once
#include <stdint.h>

#define TARGET_LABEL                   "ZV-E1 2.02"
#define TARGET_DAEMON_NAME             "zv_usb_ssd_ram"
#define TARGET_LOG_PATH                "/tmp_wbshd/usb_ssd_ram.log"
#define TARGET_LOCK_PATH               "/tmp_wbshd/usb_ssd_ram.lock"
#define TARGET_BIN_PATH                "/tmp_wbshd/zv_usb_ssd_ram"

/* Single-slot body: target Slot 1 (0x1000) ONLY via live InfraMediaConfig match.
 * No blind TARGET_SLOT_FALLBACK — aborts safely if 0x1000 is not found in live MCFG. */
#define TARGET_MEDIA_ID                0x1000u
#define TARGET_SLOT1_ID                0x1000u
#define TARGET_REQUIRE_DISTINCT_SLOT1  0
#define TARGET_SLOT_DESC               "Slot 1"

/* Tally IPC queue not independently verified on ZV-E1 2.02: disabled. */
#define TARGET_HAS_VERIFIED_TALLY      0

/* libInfraMediaConfig.so */
#define MCFG_SINGLETON_PTR_OFF         0x0001c478ULL /* InfraMediaConfigMcmd::mp_infraIns */

/* libInfraMediaCommon.so */
#define MCMN_DEVINFO_PTR_OFF           0x0007a5a0ULL
#define MCMN_DEVINFO_CNT_OFF           0x0007a58cULL
#define MCMN_FN_SCSI_OPEN_OFF          0x0003ef78ULL
#define MCMN_FN_RM_OPEN_OFF            0x0003c450ULL

/* Byte-verified 5-instruction RAM patch inside mcmn_drv_scsi_open -> "/dev/sda" @ 0x5452c */
#define MCMN_PATCH_ADRP_OFF            0x0003efe4ULL
#define MCMN_PATCH_ADRP_ORIG           0xf9403660u
#define MCMN_PATCH_ADRP_NEW            0xd00000b6u /* adrp x22, #0x54000 */

#define MCMN_PATCH_ADD_OFF             0x0003eff0ULL
#define MCMN_PATCH_ADD_ORIG            0xf9400016u
#define MCMN_PATCH_ADD_NEW             0x9114b2d6u /* add x22, x22, #0x52c ("/dev/sda") */

#define MCMN_PATCH_XFER_OFF            0x0003f338ULL
#define MCMN_PATCH_XFER_ORIG           0xd2a00040u
#define MCMN_PATCH_XFER_NEW            0xd2a00200u /* mov x0, #0x100000 (1 MB DMA) */

#define MCMN_PATCH_SPD_OFF             0x0003f340ULL
#define MCMN_PATCH_SPD_ORIG            0x52800061u
#define MCMN_PATCH_SPD_NEW             0x52805a01u /* mov w1, #0x2d0 (V90 720 Mbps) */

#define MCMN_PATCH_TYPE_OFF            0x0003f364ULL
#define MCMN_PATCH_TYPE_ORIG           0x52906000u
#define MCMN_PATCH_TYPE_NEW            0x52904040u /* mov w0, #0x8202 (SDXC) */
