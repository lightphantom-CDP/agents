// Age-3-friendly English + Mandarin vocabulary bank

export const VOCAB_ITEMS = [
  // Fruits
  { id: "apple", emoji: "🍎", en: "Apple", zh: "苹果", pinyin: "Píng guǒ", color: "#ff6b6b", category: "fruit" },
  { id: "banana", emoji: "🍌", en: "Banana", zh: "香蕉", pinyin: "Xiāng jiāo", color: "#ffd43b", category: "fruit" },
  { id: "orange", emoji: "🍊", en: "Orange", zh: "橙子", pinyin: "Chéng zi", color: "#ff922b", category: "fruit" },
  { id: "grape", emoji: "🍇", en: "Grapes", zh: "葡萄", pinyin: "Pú táo", color: "#9775fa", category: "fruit" },
  { id: "watermelon", emoji: "🍉", en: "Watermelon", zh: "西瓜", pinyin: "Xī guā", color: "#51cf66", category: "fruit" },
  { id: "strawberry", emoji: "🍓", en: "Strawberry", zh: "草莓", pinyin: "Cǎo méi", color: "#ff4d6d", category: "fruit" },

  // Animals
  { id: "dog", emoji: "🐶", en: "Puppy", zh: "小狗", pinyin: "Xiǎo gǒu", color: "#f59f00", category: "animal" },
  { id: "cat", emoji: "🐱", en: "Kitty", zh: "小猫", pinyin: "Xiǎo māo", color: "#ffa94d", category: "animal" },
  { id: "duck", emoji: "🦆", en: "Duck", zh: "鸭子", pinyin: "Yā zi", color: "#fcc419", category: "animal" },
  { id: "frog", emoji: "🐸", en: "Frog", zh: "青蛙", pinyin: "Qīng wā", color: "#40c057", category: "animal" },
  { id: "rabbit", emoji: "🐰", en: "Bunny", zh: "兔子", pinyin: "Tù zi", color: "#f783ac", category: "animal" },
  { id: "fish", emoji: "🐟", en: "Fish", zh: "小鱼", pinyin: "Xiǎo yú", color: "#339af0", category: "animal" },
  { id: "lion", emoji: "🦁", en: "Lion", zh: "狮子", pinyin: "Shī zi", color: "#ff922b", category: "animal" },
  { id: "panda", emoji: "🐼", en: "Panda", zh: "熊猫", pinyin: "Xióng māo", color: "#495057", category: "animal" },

  // Nature / Fun
  { id: "star", emoji: "⭐", en: "Star", zh: "星星", pinyin: "Xīng xing", color: "#ffd43b", category: "nature" },
  { id: "sun", emoji: "☀️", en: "Sun", zh: "太阳", pinyin: "Tài yáng", color: "#fab005", category: "nature" },
  { id: "rainbow", emoji: "🌈", en: "Rainbow", zh: "彩虹", pinyin: "Cǎi hóng", color: "#748ffc", category: "nature" },
  { id: "car", emoji: "🚗", en: "Car", zh: "汽车", pinyin: "Qì chē", color: "#ff6b6b", category: "toy" }
];

export const COLOR_TARGETS = [
  { id: "red", emoji: "🔴", animal: "🍎", en: "Red", zh: "红色", pinyin: "Hóng sè", hex: "#ff5c5c", light: "#ffe3e3" },
  { id: "blue", emoji: "🔵", animal: "🐳", en: "Blue", zh: "蓝色", pinyin: "Lán sè", hex: "#339af0", light: "#d0ebff" },
  { id: "yellow", emoji: "🟡", animal: "🐥", en: "Yellow", zh: "黄色", pinyin: "Huáng sè", hex: "#fcc419", light: "#fff3bf" },
  { id: "green", emoji: "🟢", animal: "🐸", en: "Green", zh: "绿色", pinyin: "Lǜ sè", hex: "#40c057", light: "#d3f9d8" }
];

export const ACTION_PROMPTS = [
  {
    id: "jump",
    emoji: "🦘",
    en: "Jump High!",
    zh: "跳一跳！",
    pinyin: "Tiào yi tiào!",
    pose: "jump",
    tip: "Jump up or press Jump!"
  },
  {
    id: "handsUp",
    emoji: "🙌",
    en: "Hands Up!",
    zh: "举起手！",
    pinyin: "Jǔ qǐ shǒu!",
    pose: "handsUp",
    tip: "Raise both hands high!"
  },
  {
    id: "squat",
    emoji: "🐸",
    en: "Squat Down!",
    zh: "蹲下来！",
    pinyin: "Dūn xià lái!",
    pose: "squat",
    tip: "Bend your knees like a frog!"
  },
  {
    id: "left",
    emoji: "⬅️",
    en: "Move Left!",
    zh: "向左走！",
    pinyin: "Xiàng zuǒ zǒu!",
    pose: "left",
    tip: "Step or lean to the left!"
  },
  {
    id: "right",
    emoji: "➡️",
    en: "Move Right!",
    zh: "向右走！",
    pinyin: "Xiàng yòu zǒu!",
    pose: "right",
    tip: "Step or lean to the right!"
  },
  {
    id: "freeze",
    emoji: "🧊",
    en: "Freeze Like a Statue!",
    zh: "不许动！",
    pinyin: "Bù xǔ dòng!",
    pose: "freeze",
    tip: "Stay super still for 2 seconds!"
  }
];

export const PRAISE_PHRASES = [
  { en: "Great job!", zh: "太棒了！", pinyin: "Tài bàng le!" },
  { en: "Awesome!", zh: "真厉害！", pinyin: "Zhēn lì hài!" },
  { en: "Way to go!", zh: "加油！", pinyin: "Jiā yóu!" },
  { en: "Super star!", zh: "超级棒！", pinyin: "Chāo jí bàng!" }
];
