// Opt-in sprint preference shared by a game profile and the Android pause menu.
// Profiles with matching game-side hooks set DM_SPRINT_MODE=original|hold|toggle
// and optionally DM_SPRINT_BUTTON=stick|button. Other profiles leave it absent.
#ifndef DM_SPRINT_MODE_H
#define DM_SPRINT_MODE_H
#include <string.h>

// Menu choice: 0 original, 1 hold stick, 2 toggle stick, 3 hold B, 4 toggle B.
// Missing or invalid configuration disables the preference and its state writes.
static inline int dm_sprint_parse(const char *mode, const char *button) {
    if (!mode) return -1;
    int m = !strcmp(mode, "original") ? 0 : !strcmp(mode, "hold") ? 1 : !strcmp(mode, "toggle") ? 2 : -1;
    if (m < 0 || (button && strcmp(button, "stick") && strcmp(button, "button"))) return -1;
    return m && button && !strcmp(button, "button") ? m + 2 : m;
}
static inline unsigned dm_sprint_mode(int choice) { return choice > 0 && choice <= 4 ? (unsigned)(choice - 1) % 2 + 1 : 0; }
static inline unsigned dm_sprint_button(int choice) { return choice >= 3 && choice <= 4; }
int dm_sprint_choice(void);            // -1 when the profile has not opted in
void dm_sprint_set(int choice);        // pause-menu choice; unsupported profiles ignore it
#endif
