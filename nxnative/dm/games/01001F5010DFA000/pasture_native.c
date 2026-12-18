/* PLA 1.1.1 pasture operations, compiled freestanding for pasture_patches.py.
 * Only the selected pasture is reordered. Native SwapStorageSlots moves the
 * complete encrypted 0x168-byte records and their occupancy bits. No field,
 * party, held selection, release selection, or checksum is rewritten here.
 */
typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;
typedef unsigned long uptr;
#define PTR(p,o) (*(void **)((u8 *)(p)+(o)))
#define U32(p,o) (*(u32 *)((u8 *)(p)+(o)))
#define U8(p,o) (*(u8 *)((u8 *)(p)+(o)))
extern uptr SAVE_GOT;
extern void ReadStorageSlot(void *,void **,u32,u32);
extern void SwapStorageSlots(void *,u32,u32,u32,u32,void *);
extern u32 Species(void *);
extern int SearchMatches(void *,void *,u32);
extern u32 CursorIndex(void *,u32);
extern u32 ExtraPastures(void);
extern void SetCursor(void *,u32,u32,u32,u32);
extern void SetPasture(void *,u32);
extern void RebuildPane(void *,u32);
extern void RefreshSearch(void *);
extern const u16 hisui_dex[906];
struct PendingSelection { void *view; u32 slot; u32 reserved; };
extern struct PendingSelection PasturePending;

static int allowed(void *view) {
    void *config=PTR(view,0x1648);
    return config && U32(config,0)==0 && U32(view,0x167c)==1 &&
           U32(view,0x6e0)==0 && U8(view,0x6f8)==0;
}

/* Called instead of the overview row's stock ClearActions, never mon rows. */
void pasture_menu(void *entry,void *view) {
    PasturePending.view=0; /* New overview rows invalidate any prior owner. */
    u32 *actions=(u32 *)((u8 *)entry+0x2c);
    for(u32 i=0;i<7;i++) actions[i]=0;
    if(!allowed(view)) return;
    actions[0]=9;  /* Open pasture: stock overview selection route. */
    actions[1]=10; /* Sort this pasture by Hisui Pokédex number. */
    actions[2]=11; /* Sort this pasture by localized species name. */
    actions[3]=12; /* Compact this pasture, keeping relative order. */
    void *search=PTR(view,0x1658);
    if(search && U8(search,0x16)) { actions[4]=13; actions[5]=2; }
    else actions[4]=2;
}

/* Sorting keys are collected before any write. Stable insertion order then
 * uses <=29 native swaps; PokemonParams are stock decoded scratch objects. */
void pasture_action(void *state,u32 action) {
    PasturePending.view=0;
    void *view=PTR(state,0x90);
    if(!view || !allowed(view) || action<10 || action>13) return;
    void **singleton=(void **)SAVE_GOT;
    if(!singleton || !*singleton) return;
    void *manager=*singleton;
    void *storage=PTR(manager,0x240), *boxes=PTR(manager,0x248);
    void *mon=PTR(view,0x1660), *heap=PTR(view,8);
    if(!storage || !boxes || !mon || !heap) return;
    u32 box=CursorIndex(view,1), count=U8(boxes,0x4a8);
    if(count==32) count=29+ExtraPastures();
    if(count>32) count=32;
    if(box>=count || box>=32) return;
    if(action==13) {
        void *search=PTR(view,0x1658);
        if(!search || !U8(search,0x16)) return;
        u32 original_slot=CursorIndex(view,0), slot=original_slot;
        if(slot>=30) slot=29;
        u32 total=count*30, current=box*30+slot;
        for(u32 n=0;n<total;n++) {
            current++; if(current==total) current=0;
            u32 b=current/30, s=current%30;
            ReadStorageSlot(storage,&mon,b,s);
            if(Species(mon) && SearchMatches(search,mon,1)) {
                SetPasture(boxes,b);
                SetCursor(view,b,0,1,0);
                PasturePending.slot=s;
                PasturePending.view=view;
                RebuildPane(view,0);
                RefreshSearch(view);
                return;
            }
        }
        /* Default dispatch still closes the overview, whose native animation
         * resets the mon cursor to zero. Carry the original slot through that
         * same one-shot restoration used by a successful match. */
        PasturePending.slot=original_slot;
        PasturePending.view=view;
        return; /* No match: preserve selection through the close, and all data. */
    }
    const u16 *names=0; u32 name_count=0;
    if(action==11) {
        void *search_view=PTR(state,0x98);
        void *name_table=search_view ? PTR(search_view,0x5b8) : 0;
        if(!name_table) return;
        names=(const u16 *)PTR(name_table,0xa0);
        name_count=U32(name_table,0xa8)/2;
        if(!names || !name_count || name_count>2048) return;
    }
    u32 keys[30], order[30], position[30], occupant[30];
    for(u32 i=0;i<30;i++) {
        ReadStorageSlot(storage,&mon,box,i);
        u32 species=Species(mon), key=0xffffffffu;
        if(species) {
            if(action==12) key=0;
            else if(action==10) {
                u32 dex=species<906 ? hisui_dex[species] : 0;
                key=dex ? dex : 0x10000+species;
            } else {
                key=0x10000+species;
                for(u32 j=0;j<name_count;j++) if(names[j]==species) { key=j; break; }
            }
        }
        keys[i]=key; order[i]=i; position[i]=i; occupant[i]=i;
    }
    for(u32 i=1;i<30;i++) {
        u32 original=order[i], j=i;
        while(j && keys[order[j-1]]>keys[original]) { order[j]=order[j-1]; j--; }
        order[j]=original;
    }
    for(u32 i=0;i<30;i++) {
        u32 from=position[order[i]];
        if(from==i) continue;
        SwapStorageSlots(storage,box,i,box,from,heap);
        u32 displaced=occupant[i];
        occupant[i]=order[i]; occupant[from]=displaced;
        position[order[i]]=i; position[displaced]=from;
    }
    SetPasture(boxes,box);
    SetCursor(view,0,0,0,0);
    RebuildPane(view,0);
    RebuildPane(view,1);
    RefreshSearch(view);
}

/* The native overview close resets the mon cursor to zero. Consume exactly
 * once at that reset, after the search's target pasture has become current.
 * A mismatched owner is cleared, never applied to a later/reused UI object. */
void pasture_restore_cursor(void *view,u32 index,u32 column,u32 pane,u32 active) {
    void *owner=PasturePending.view;
    u32 slot=PasturePending.slot;
    PasturePending.view=0;
    SetCursor(view,index,column,pane,active);
    if(owner==view && slot<30 && U32(view,0x167c)==0)
        SetCursor(view,slot,0,0,1);
}

/* Hisui species-to-number mapping, independently complete over1..242.
 * PKHeX personal_la SHA2568db781ca2028e65c17663b6a23366d8a50e89403e724999e59e5ccc2746d6929.
 * https://github.com/kwsch/PKHeX/tree/master/PKHeX.Core/Resources/byte/personal
 */
const u16 hisui_dex[906]={
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,56,57,0,0,0,0,0,0,0,0,200,201,168,169,0,0,34,35,0,0,0,53,54,
    0,0,0,0,0,0,68,69,0,0,150,151,0,0,0,58,59,60,154,155,156,0,0,0,
    170,171,46,47,48,23,24,0,0,177,178,0,0,0,0,0,0,0,0,0,136,137,138,118,
    0,0,0,0,192,193,0,0,0,0,0,0,125,0,0,120,121,87,95,0,0,0,0,0,
    0,0,77,72,0,183,175,0,0,80,81,0,0,25,26,27,28,133,0,0,0,0,0,52,
    0,0,0,0,0,0,0,0,0,0,0,4,5,6,0,0,0,0,0,0,0,0,0,0,
    0,36,0,0,55,199,0,127,128,0,0,0,0,0,0,0,0,124,0,0,0,0,78,0,
    0,105,0,0,29,30,140,0,197,142,0,0,0,0,0,185,119,0,0,84,74,0,75,202,
    112,113,0,0,212,213,0,146,147,0,165,0,0,0,0,0,0,134,49,0,0,0,0,182,
    174,0,88,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,18,19,20,21,22,0,0,0,0,0,0,0,0,0,0,101,102,103,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,190,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,90,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,97,98,0,0,0,0,0,0,0,0,0,0,0,0,0,0,158,159,0,196,0,
    0,205,206,143,144,145,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,130,131,132,61,62,63,161,162,163,12,13,14,10,11,39,40,15,16,17,89,91,
    208,209,210,211,43,44,45,70,71,109,41,42,66,67,82,83,79,37,38,64,65,198,141,152,
    153,195,110,111,180,181,123,76,86,157,139,187,188,189,51,223,224,107,108,148,149,99,100,92,
    172,173,164,217,218,204,179,126,122,96,184,176,129,106,31,32,186,214,135,104,191,160,207,194,
    225,226,227,235,236,228,229,237,230,239,240,242,241,238,0,0,0,0,0,0,0,7,8,9,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,93,94,166,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,219,220,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,221,222,0,0,0,0,0,0,0,0,0,0,0,0,231,232,0,0,233,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,33,0,0,0,115,116,117,0,0,0,0,0,215,216,0,0,0,0,0,0,
    0,0,1,2,3,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,50,73,114,167,203,85,234,
};
