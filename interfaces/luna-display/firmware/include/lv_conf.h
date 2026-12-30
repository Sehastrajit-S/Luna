#ifndef LV_CONF_H
#define LV_CONF_H
#define LV_COLOR_DEPTH 16
#if defined(ARDUINO)
#define LV_MEM_SIZE (56 * 1024U)
#else
#define LV_MEM_SIZE (256 * 1024U)
#endif
#define LV_DEF_REFR_PERIOD 25
#define LV_FONT_MONTSERRAT_12 1
#define LV_FONT_MONTSERRAT_14 1
#define LV_FONT_MONTSERRAT_16 1
#define LV_FONT_MONTSERRAT_20 1
#define LV_FONT_MONTSERRAT_28 1
#define LV_FONT_MONTSERRAT_48 1
#define LV_FONT_DEFAULT &lv_font_montserrat_14
#define LV_USE_LOG 0
#define LV_BUILD_EXAMPLES 0
#endif
