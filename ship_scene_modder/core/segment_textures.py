"""Which textures the game's code shows on a model's empty texture slots.

Eyes, mouths and a few other surfaces name a "segment" instead of a texture, and the actor's
code points that segment at one of several textures each frame. Most are found by name
(``...EyeOpenTex``); these are the ones whose names don't say it, in the code's order, so the
first is how the character normally looks.
"""

SEGMENT_TEXTURES = {
    "object_ah": {
        0x08: (
            "object_ah_Tex_006D70",
            "object_ah_Tex_007570",
            "object_ah_Tex_007D70",
            "object_ah_Tex_008570",
        ),
        0x09: (
            "object_ah_Tex_008D70",
            "object_ah_Tex_009570",
        ),
    },
    "object_ahg": {
        0x0A: (
            "gAhgEyeOpenTex",
            "gAhgEyeHalfTex",
            "gAhgEyeClosedTex",
        ),
    },
    "object_aob": {
        0x0A: (
            "gMamamuYanEyeOpenTex",
            "gMamamuYanEyeHalfTex",
            "gMamamuYanEyeClosedTex",
        ),
    },
    "object_az": {
        0x09: (
            "gBeaverYoungerBrotherBeltRedTex",
            "gBeaverYoungerBrotherBeltGreenTex",
            "gBeaverYoungerBrotherBeltBlueTex",
        ),
    },
    "object_bji": {
        0x08: (
            "object_bji_Tex_0049F0",
            "object_bji_Tex_004E70",
            "object_bji_Tex_005270",
        ),
    },
    "object_bob": {
        0x0A: (
            "gHylianWoman2EyeOpenTex",
            "gHylianWoman2EyeHalfTex",
            "gHylianWoman2EyeClosedTex",
        ),
    },
    "object_boj": {
        0x0A: (
            "object_boj_Tex_0062B0",
            "object_boj_Tex_0063B0",
            "object_boj_Tex_0064B0",
        ),
    },
    "object_boss02": {
        0x08: (
            "gTwinmoldRedSkinTex",
            "gTwinmoldBlueSkinTex",
        ),
    },
    "object_boss07": {
        0x08: (
            "gMajorasMaskWithNormalEyesTex",
            "gMajorasMaskWithDullEyesTex",
        ),
    },
    "object_boss_hakugin": {
        0x08: (
            "gGohtMetalPlateWithCirclePatternTex",
        ),
    },
    "object_cs": {
        0x09: (
            "gBomberNumber1Tex",
            "gBomberNumber2Tex",
            "gBomberNumber3Tex",
            "gBomberNumber4Tex",
            "gBomberNumber5Tex",
            "gBomberWhiteShirtBackTex",
        ),
    },
    "object_dai": {
        0x08: (
            "object_dai_Tex_0107B0",
            "object_dai_Tex_010FB0",
            "object_dai_Tex_0117B0",
            "object_dai_Tex_011FB0",
            "object_dai_Tex_0127B0",
        ),
    },
    "object_ds2n": {
        0x08: (
            "gDs2nEyeOpenTex",
            "gDs2nEyeHalfTex",
            "gDs2nEyeClosedTex",
        ),
    },
    "object_dt": {
        0x09: (
            "gDotourEyebrowHighTex",
            "gDotourEyebrowMidTex",
            "gDotourEyebrowLowTex",
        ),
    },
    "object_dy_obj": {
        0x08: (
            "object_dy_obj_Tex_017D88",
            "object_dy_obj_Tex_018588",
            "object_dy_obj_Tex_018D88",
            "object_dy_obj_Tex_019588",
            "object_dy_obj_Tex_019D88",
        ),
    },
    "object_fr": {
        0x08: (
            "gFrogIrisOpenTex",
            "gFrogIrisClosedTex",
        ),
        0x09: (
            "gFrogIrisOpenTex",
            "gFrogIrisClosedTex",
        ),
    },
    "object_gg": {
        0x08: (
            "object_gg_Tex_009260",
            "object_gg_Tex_009660",
            "object_gg_Tex_009A60",
            "object_gg_Tex_009E60",
        ),
    },
    "object_gk": {
        0x08: (
            "object_gk_Tex_00F720",
            "object_gk_Tex_00FF20",
            "object_gk_Tex_010720",
            "object_gk_Tex_010F20",
        ),
    },
    "object_in": {
        0x08: (
            "object_in_Tex_0035E0",
            "object_in_Tex_004820",
            "object_in_Tex_004C20",
            "object_in_Tex_0043E0",
        ),
        0x09: (
            "object_in_Tex_003520",
        ),
    },
    "object_in2": {
        0x08: (
            "object_in2_Tex_0054A8",
            "object_in2_Tex_005028",
            "object_in2_Tex_006828",
            "object_in2_Tex_005CE8",
            "object_in2_Tex_006C68",
        ),
    },
    "object_kbt": {
        0x08: (
            "object_kbt_Tex_00B5B8",
            "object_kbt_Tex_00BDB8",
            "object_kbt_Tex_00C5B8",
            "object_kbt_Tex_00CDB8",
            "object_kbt_Tex_00D5B8",
        ),
        0x09: (
            "object_kbt_Tex_00A5B8",
            "object_kbt_Tex_00ADB8",
        ),
    },
    "object_lightswitch": {
        0x08: (
            "object_lightswitch_Tex_000C20",
            "object_lightswitch_Tex_000420",
            "object_lightswitch_Tex_001420",
        ),
    },
    "object_mm": {
        0x08: (
            "object_mm_Tex_002950",
            "object_mm_Tex_002750",
        ),
    },
    "object_mnk": {
        0x08: (
            "object_mnk_Tex_015020",
            "object_mnk_Tex_015920",
            "object_mnk_Tex_016120",
            "object_mnk_Tex_016920",
            "object_mnk_Tex_017120",
            "object_mnk_Tex_017920",
            "object_mnk_Tex_018120",
        ),
    },
    "object_osn": {
        0x09: (
            "gHappyMaskSalesmanSmileTex",
            "gHappyMaskSalesmanFrownTex",
        ),
    },
    "object_pamera": {
        0x08: (
            "object_pamera_Tex_0066E8",
            "object_pamera_Tex_006AE8",
            "object_pamera_Tex_006EE8",
        ),
        0x09: (
            "object_pamera_Tex_0072E8",
            "object_pamera_Tex_0073E8",
        ),
        0x0A: (
            "object_pamera_Tex_0074E8",
            "object_pamera_Tex_0078E8",
        ),
    },
    "object_rz": {
        0x09: (
            "object_rz_Tex_00BC50",
            "object_rz_Tex_00C190",
            "object_rz_Tex_00C590",
            "object_rz_Tex_00C990",
            "object_rz_Tex_00CD90",
        ),
    },
    "object_slime": {
        0x09: (
            "gChuchuEyeOpenTex",
            "gChuchuEyeHalfTex",
            "gChuchuEyeClosedTex",
        ),
    },
    "object_ssh": {
        0x08: (
            "object_ssh_Tex_001970",
            "object_ssh_Tex_001DF0",
            "object_ssh_Tex_0021F0",
        ),
    },
    "object_tite": {
        0x08: (
            "object_tite_Tex_001300",
            "object_tite_Tex_001700",
            "object_tite_Tex_001900",
            "object_tite_Tex_001B00",
            "object_tite_Tex_001F00",
            "object_tite_Tex_002100",
        ),
        0x09: (
            "object_tite_Tex_001300",
            "object_tite_Tex_001700",
            "object_tite_Tex_001900",
            "object_tite_Tex_001B00",
            "object_tite_Tex_001F00",
            "object_tite_Tex_002100",
        ),
        0x0A: (
            "object_tite_Tex_001300",
            "object_tite_Tex_001700",
            "object_tite_Tex_001900",
            "object_tite_Tex_001B00",
            "object_tite_Tex_001F00",
            "object_tite_Tex_002100",
        ),
    },
    "object_tk": {
        0x08: (
            "object_tk_Tex_004390",
            "object_tk_Tex_004B90",
            "object_tk_Tex_005390",
        ),
    },
    "object_trt": {
        0x09: (
            "gKotakeEyeOpenTex",
            "gKotakeEyeHalfTex",
            "gKotakeEyeClosedTex",
        ),
    },
    "object_tru": {
        0x09: (
            "gKoumeEyeOpenTex",
            "gKoumeEyeHalfTex",
            "gKoumeEyeClosedTex",
        ),
    },
    "object_tsn": {
        0x08: (
            "object_tsn_Tex_0073B8",
            "object_tsn_Tex_0085B8",
        ),
    },
    "object_zl1": {
        0x08: (
            "gChildZelda1EyeOpenLookingRightTex",
            "gChildZelda1EyeOpenLookingLeftTex",
            "gChildZelda1EyeOpenLookingUpRightTex",
            "gChildZelda1EyeHalf1Tex",
            "gChildZelda1EyeHalf2Tex",
            "gChildZelda1EyeClosedTex",
            "gChildZelda1EyeWideTex",
        ),
        0x09: (
            "gChildZelda1EyeOpenLookingRightTex",
            "gChildZelda1EyeOpenLookingLeftTex",
            "gChildZelda1EyeOpenLookingUpRightTex",
            "gChildZelda1EyeHalf1Tex",
            "gChildZelda1EyeHalf2Tex",
            "gChildZelda1EyeClosedTex",
            "gChildZelda1EyeWideTex",
        ),
        0x0A: (
            "gChildZelda1MouthNeutralTex",
            "gChildZelda1MouthFrowningTex",
            "gChildZelda1MouthOpenTex",
            "gChildZelda1MouthOpenSmilingTex",
        ),
    },
    "object_zl4": {
        0x09: (
            "gDmZl4EyeOpenNormalTex",
            "gDmZl4EyeHalfTex",
            "gDmZl4EyeClosedTex",
            "gDmZl4EyeWideTex",
            "gDmZl4EyeHappyTex",
            "gDmZl4EyeOpenLookingLeftTex",
            "gDmZl4EyeOpenLookingRightTex",
        ),
        0x0A: (
            "gZl4MouthNeutralTex",
            "gZl4MouthOpenSmilingTex",
            "gZl4MouthFrowningTex",
            "gZl4MouthOpenTex",
        ),
    },
    "object_zog": {
        0x08: (
            "object_zog_Tex_024750",
            "object_zog_Tex_024F50",
            "object_zog_Tex_025750",
        ),
        0x09: (
            "object_zog_Tex_025F50",
            "object_zog_Tex_026750",
        ),
    },
    "object_zov": {
        0x08: (
            "gLuluMouthClosedTex",
            "gLuluMouthOpenTex",
        ),
        0x09: (
            "gLuluEyeOpenTex",
            "gLuluEyeHalfTex",
            "gLuluEyeClosedTex",
        ),
    },
}
