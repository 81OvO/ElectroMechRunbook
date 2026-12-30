const job={"parts":[{"ref":"J2","id":"1e5b3961cc700bec","start":[29.0,30.0,0.0],"target":[31.54,30.0,0.0],"lock":false}],"steps":[{"key":"PROBE_V:0","op":"delete","id":"d2c8a223c79c65a8","kind":"LINE"},{"key":"PROBE_V:1","op":"delete","id":"c13a80140f0c6303","kind":"LINE"},{"key":"PROBE_RST:0","op":"delete","id":"b093a005b5292b2a","kind":"LINE"},{"key":"PROBE_RST:1","op":"delete","id":"6fff8cbfe0aae48c","kind":"LINE"},{"key":"PROBE_RST:2","op":"delete","id":"93f453f68f9e3d2a","kind":"LINE"},{"key":"PROBE_RST:3","op":"delete","id":"1ffe98fefc8079d5","kind":"LINE"},{"key":"PROBE_RST:4","op":"delete","id":"0ea4e3e73a2b759e","kind":"LINE"},{"key":"PROBE_RST:5","op":"delete","id":"a01b04da291d2f25","kind":"LINE"},{"key":"PROBE_DIO:0","op":"delete","id":"dee4cae43080c6e6","kind":"LINE"},{"key":"PROBE_DIO:1","op":"delete","id":"9a24d88cbaf7abc6","kind":"LINE"},{"key":"PROBE_CLK:0","op":"delete","id":"91ed47df79345734","kind":"LINE"},{"key":"PROBE_CLK:1","op":"delete","id":"67124d26beeee01b","kind":"LINE"},{"key":"PROBE_G:0","op":"delete","id":"a320da02f39344e3","kind":"LINE"},{"key":"VIA/PROBE_G_V","op":"delete","id":"a8395586b125cefe","kind":"VIA"},{"key":"FILL/GND_X28875_35000_0","op":"delete","id":"8f635c64e15ceb31","kind":"FILL"},{"key":"FILL/GND_X35000_57400_0","op":"delete","id":"2d53b6706e77606d","kind":"FILL"},{"key":"VIA/PROBE_G_V","op":"create","kind":"VIA","lock":false,"net":"GND","x":36.62,"y":28.5,"hole":0.3,"diameter":0.65},{"key":"VIA/SENSE2_V1","op":"create","kind":"VIA","lock":false,"net":"AUX","x":35,"y":14.35,"hole":0.3,"diameter":0.65},{"key":"VIA/SENSE2_V2","op":"create","kind":"VIA","lock":false,"net":"AUX","x":35,"y":17.25,"hole":0.3,"diameter":0.65},{"key":"VIA/SENSE2_FG_V","op":"create","kind":"VIA","lock":false,"net":"GND","x":29.5,"y":11.95,"hole":0.3,"diameter":0.65},{"key":"VIA/SENSE2_G1_V","op":"create","kind":"VIA","lock":false,"net":"GND","x":48,"y":26.55,"hole":0.3,"diameter":0.65},{"key":"VIA/SENSE2_G2_V","op":"create","kind":"VIA","lock":false,"net":"GND","x":48,"y":25.45,"hole":0.3,"diameter":0.65},{"key":"POL_Q2.E1","op":"create","kind":"FILL","lock":false,"layer":3,"net":"","circle":[49.225,27.55,0.25]},{"key":"J2_PIN1","op":"modify","id":"d80693740ff1be52","kind":"STRING","lock":false,"text":"1","layer":3,"center":[31.54,32.1],"height":1.0,"width":0.15},{"key":"J2_ARROW:0","op":"modify","id":"903a746e2cfa6a6a","kind":"POLY","lock":false,"layer":3,"net":"","points":[[32.615,32.1],[40.625,32.1]],"width":0.15},{"key":"J2_ARROW:1","op":"modify","id":"7b7816a29f862103","kind":"POLY","lock":false,"layer":3,"net":"","points":[[40.025,31.775],[40.625,32.1]],"width":0.15},{"key":"J2_ARROW:2","op":"modify","id":"20cda2ea40e21356","kind":"POLY","lock":false,"layer":3,"net":"","points":[[40.025,32.425],[40.625,32.1]],"width":0.15},{"key":"J2_PIN5","op":"modify","id":"003736fb910200a8","kind":"STRING","lock":false,"text":"5","layer":3,"center":[41.7,32.1],"height":1.0,"width":0.15},{"key":"PROBE_V:0","op":"create","kind":"LINE","lock":false,"start":[28.75,24.5],"end":[31.54,27.29],"net":"V33","layer":1,"width":0.2},{"key":"PROBE_V:1","op":"create","kind":"LINE","lock":false,"start":[31.54,27.29],"end":[31.54,30],"net":"V33","layer":1,"width":0.2},{"key":"PROBE_RST:0","op":"create","kind":"LINE","lock":false,"start":[29.8,24.5],"end":[32.81,27.51],"net":"NRST","layer":1,"width":0.2},{"key":"PROBE_RST:1","op":"create","kind":"LINE","lock":false,"start":[32.81,27.51],"end":[32.81,31.2],"net":"NRST","layer":1,"width":0.2},{"key":"PROBE_RST:2","op":"create","kind":"LINE","lock":false,"start":[32.81,31.2],"end":[33.61,32],"net":"NRST","layer":1,"width":0.2},{"key":"PROBE_RST:3","op":"create","kind":"LINE","lock":false,"start":[33.61,32],"end":[40.7,32],"net":"NRST","layer":1,"width":0.2},{"key":"PROBE_RST:4","op":"create","kind":"LINE","lock":false,"start":[40.7,32],"end":[41.7,31],"net":"NRST","layer":1,"width":0.2},{"key":"PROBE_RST:5","op":"create","kind":"LINE","lock":false,"start":[41.7,31],"end":[41.7,30.0],"net":"NRST","layer":1,"width":0.2},{"key":"PROBE_DIO:0","op":"create","kind":"LINE","lock":false,"start":[30.7,24.5],"end":[34.08,27.88],"net":"SWDIO","layer":1,"width":0.2},{"key":"PROBE_DIO:1","op":"create","kind":"LINE","lock":false,"start":[34.08,27.88],"end":[34.08,30.0],"net":"SWDIO","layer":1,"width":0.2},{"key":"PROBE_CLK:0","op":"create","kind":"LINE","lock":false,"start":[35.5,24.5],"end":[39.16,28.16],"net":"SWCLK","layer":1,"width":0.2},{"key":"PROBE_CLK:1","op":"create","kind":"LINE","lock":false,"start":[39.16,28.16],"end":[39.16,30.0],"net":"SWCLK","layer":1,"width":0.2},{"key":"PROBE_G:0","op":"create","kind":"LINE","lock":false,"start":[36.62,30.0],"end":[36.62,28.5],"net":"GND","layer":1,"width":0.35},{"key":"SENSE2_PIN:0","op":"create","kind":"LINE","lock":false,"start":[27.125,17.225],"end":[29.025,17.225],"net":"AUX","layer":1,"width":0.2},{"key":"SENSE2_PIN:1","op":"create","kind":"LINE","lock":false,"start":[29.025,17.225],"end":[29.8,16.45],"net":"AUX","layer":1,"width":0.2},{"key":"SENSE2_PIN:2","op":"create","kind":"LINE","lock":false,"start":[29.8,16.45],"end":[29.8,15.4],"net":"AUX","layer":1,"width":0.2},{"key":"SENSE2_PIN:3","op":"create","kind":"LINE","lock":false,"start":[29.8,15.4],"end":[28.75,14.35],"net":"AUX","layer":1,"width":0.2},{"key":"SENSE2_PIN:4","op":"create","kind":"LINE","lock":false,"start":[28.75,14.35],"end":[28.75,13.95],"net":"AUX","layer":1,"width":0.2},{"key":"SENSE2_PIN:5","op":"create","kind":"LINE","lock":false,"start":[28.75,13.95],"end":[27.9,13.1],"net":"AUX","layer":1,"width":0.2},{"key":"SENSE2_OUT:0","op":"create","kind":"LINE","lock":false,"start":[28.75,14.35],"end":[35,14.35],"net":"AUX","layer":1,"width":0.2},{"key":"SENSE2_JUMP:0","op":"create","kind":"LINE","lock":false,"start":[35,14.35],"end":[35,17.25],"net":"AUX","layer":2,"width":0.2},{"key":"SENSE2_LOAD:0","op":"create","kind":"LINE","lock":false,"start":[35,17.25],"end":[39.45,21.7],"net":"AUX","layer":1,"width":0.2},{"key":"SENSE2_LOAD:1","op":"create","kind":"LINE","lock":false,"start":[39.45,21.7],"end":[54.7,21.7],"net":"AUX","layer":1,"width":0.2},{"key":"SENSE2_PHOTO:0","op":"create","kind":"LINE","lock":false,"start":[52.775,26.0],"end":[52.775,23.625],"net":"AUX","layer":1,"width":0.2},{"key":"SENSE2_PHOTO:1","op":"create","kind":"LINE","lock":false,"start":[52.775,23.625],"end":[54.7,21.7],"net":"AUX","layer":1,"width":0.2},{"key":"SENSE2_V33:0","op":"create","kind":"LINE","lock":false,"start":[39.3,9.5],"end":[40.35,9.5],"net":"V33","layer":1,"width":0.25},{"key":"SENSE2_V33:1","op":"create","kind":"LINE","lock":false,"start":[40.35,9.5],"end":[42.9,6.95],"net":"V33","layer":1,"width":0.25},{"key":"SENSE2_V33:2","op":"create","kind":"LINE","lock":false,"start":[42.9,6.95],"end":[54.8,6.95],"net":"V33","layer":1,"width":0.25},{"key":"SENSE2_V33:3","op":"create","kind":"LINE","lock":false,"start":[54.8,6.95],"end":[56,8.15],"net":"V33","layer":1,"width":0.25},{"key":"SENSE2_V33:4","op":"create","kind":"LINE","lock":false,"start":[56,8.15],"end":[56,22.45],"net":"V33","layer":1,"width":0.25},{"key":"SENSE2_V33:5","op":"create","kind":"LINE","lock":false,"start":[56,22.45],"end":[55.15,23.3],"net":"V33","layer":1,"width":0.25},{"key":"SENSE2_V33:6","op":"create","kind":"LINE","lock":false,"start":[55.15,23.3],"end":[54.7,23.3],"net":"V33","layer":1,"width":0.25},{"key":"SENSE2_FG:0","op":"create","kind":"LINE","lock":false,"start":[29.5,13.1],"end":[29.5,11.95],"net":"GND","layer":1,"width":0.35},{"key":"SENSE2_G1:0","op":"create","kind":"LINE","lock":false,"start":[49.225,26.55],"end":[48,26.55],"net":"GND","layer":1,"width":0.35},{"key":"SENSE2_G2:0","op":"create","kind":"LINE","lock":false,"start":[49.225,25.45],"end":[48,25.45],"net":"GND","layer":1,"width":0.35},{"key":"FILL/GND_X28875_35000_0","op":"create","kind":"FILL","lock":false,"layer":2,"net":"GND","clearance":0.3,"points":[[28.8,0.6],[35.075,0.6],[35.075,13.705],[34.872,13.705],[34.635,13.803],[34.453,13.985],[34.355,14.222],[34.355,14.478],[34.453,14.715],[34.58,14.842],[34.58,16.758],[34.453,16.885],[34.355,17.122],[34.355,17.378],[34.453,17.615],[34.635,17.797],[34.872,17.895],[35.075,17.895],[35.075,33.4],[28.8,33.4],[28.8,19.17],[28.828,19.17],[29.065,19.072],[29.247,18.89],[29.345,18.653],[29.345,18.397],[29.247,18.16],[29.065,17.978],[28.828,17.88],[28.8,17.88],[28.8,17.22],[28.878,17.22],[29.115,17.122],[29.297,16.94],[29.395,16.703],[29.395,16.447],[29.297,16.21],[29.17,16.083],[29.17,14.724],[30.749,13.145],[30.928,13.145],[31.165,13.047],[31.347,12.865],[31.445,12.628],[31.445,12.372],[31.347,12.135],[31.165,11.953],[30.928,11.855],[30.672,11.855],[30.435,11.953],[30.253,12.135],[30.155,12.372],[30.155,12.551],[28.8,13.906],[28.8,11.42],[31.258,11.42],[31.335,11.497],[31.572,11.595],[31.828,11.595],[32.065,11.497],[32.247,11.315],[32.345,11.078],[32.345,10.822],[32.247,10.585],[32.065,10.403],[31.828,10.305],[31.572,10.305],[31.335,10.403],[31.258,10.48],[28.8,10.48],[28.8,0.6]]},{"key":"FILL/GND_X35000_57400_0","op":"create","kind":"FILL","lock":false,"layer":2,"net":"GND","clearance":0.3,"points":[[34.925,0.6],[57.4,0.6],[57.4,33.4],[34.925,33.4],[34.925,17.895],[35.128,17.895],[35.365,17.797],[35.547,17.615],[35.645,17.378],[35.645,17.122],[35.547,16.885],[35.42,16.758],[35.42,14.842],[35.547,14.715],[35.645,14.478],[35.645,14.222],[35.547,13.985],[35.365,13.803],[35.128,13.705],[34.925,13.705],[34.925,0.6]]}],"previous":{"VIA/RD1_G_V":"c49d6a648c601043","VIA/RD2_G_V":"5000f5c1de937b2d","VIA/ESD_G_V":"6c4c357c69af79d5","VIA/TVS_GL_V":"f4b00a9e69b89c87","VIA/TVS_GR_V":"7bafa5b42ec9b258","VIA/INPUT_G_V":"50225a798e65577a","VIA/BULK_G_V":"5a3d69216addf304","VIA/BYPASS_G_V":"3452f7ff16b24b90","VIA/RST_V1":"247aec1997cd274a","VIA/RST_V2":"bd1c5631ee8e7690","VIA/PROBE_G_V":"a8395586b125cefe","VIA/PRI_V1":"93b59a0cd6c96e4a","VIA/PRI_V2":"16b71794305d4f0d","VIA/FILTER_G_V":"f95bdb178ab43582","VIA/Q1_G1_V":"113974c7bc251f96","VIA/Q1_G2_V":"65a911efc38efc26","VIA/LED_V1":"40b1158c8dc0408e","VIA/LED_V2":"67d29aa677521df8","VIA/RED_V1":"9759948a5c94be9b","VIA/RED_V2":"46f5c8922c0ad544","VIA/HAND_C_V":"d9088cc91c663667","VIA/HAND_D_V":"8fd79da831443b07","OUTLINE":"c5ae57c29a9a5d3d","ALIGN_BL:0":"f0fff9227c5b5ba9","ALIGN_BL:1":"eb03058c24ccb973","ALIGN_BR:0":"1bef080042f4d022","ALIGN_BR:1":"597bd1b25151b13b","ALIGN_TL:0":"2406b1fb7ba48cfc","ALIGN_TL:1":"eb76fa8e53865e28","TEXT_D3":"19823dbebffbf39e","TEXT_D4":"e8a6ec843f9d6f52","TEXT_S1":"f19b18aeee3e707c","POL_D3.2:0":"64551065b8d83e99","POL_D4.2:0":"846c41c360155471","POL_D1.K:0":"01a472dc15ca4faf","POL_J1.A1+B12":"ebf66ebcbfe470b2","POL_S1.A":"d4cca06e0a613103","POL_U1.1":"7a10c690a3cd1b66","POL_U2.1":"62b2a08cb6af1785","POL_D2.1":"821f84d0ca0cc544","POL_Q1.E1":"1149b5d8dc6493f8","J2_PIN1":"d80693740ff1be52","J2_ARROW:0":"903a746e2cfa6a6a","J2_ARROW:1":"7b7816a29f862103","J2_ARROW:2":"20cda2ea40e21356","J2_PIN5":"003736fb910200a8","BUS_LEFT:0":"e8893f7062766ae0","BUS_LEFT:1":"51343c4ba943072c","BUS_LINK:0":"5f102406230f6dc4","BUS_RIGHT:0":"ed8d001ae7a57be5","BUS_RIGHT:1":"6b2e5d8dd1ccea7f","BUS_FUSE:0":"f7ff846a771899ee","BUS_FUSE:1":"345e29418133379f","BUS_FUSE:2":"aaaad6712e60d469","BUS_FUSE:3":"a9da3519a4dc44d3","BUS_FUSE:4":"08b9b8e9cea9dcda","SHELL_L:0":"867e9daa9dc9c86e","SHELL_R:0":"17e830f77a14b23e","CC1_ESD:0":"25b4808bbf2084ea","CC1_ESD:1":"2910152205abf186","CC1_ESD:2":"15e64177ed3b6e39","CC2_ESD:0":"0c64e75145547a2d","CC2_ESD:1":"95f042b0e3515a13","CC1_RD:0":"6705c57ceb41d202","CC1_RD:1":"703a69aa755a8f90","CC2_RD:0":"906f61e90df15102","CC2_RD:1":"f007232fd4eba9a6","RD1_G:0":"df5cc8fa84e1a2c0","RD2_G:0":"adb47903e4a11516","ESD_G:0":"eec294ef455954e9","TVS:0":"63f47462dee9cd26","TVS:1":"9deb2d33e6d48168","TVS:2":"dd99a9af65af50cb","TVS_GL:0":"1b50d671a5947858","TVS_GR:0":"16a5bddf5c7fc509","VIN_BUS:0":"12dbec7e98ebc8ce","VIN_BUS:1":"47db62f0fb31549e","VIN_BUS:2":"998679637b49b6a0","VIN_BUS:3":"49ff70c9ba7bf46a","VIN_BUS:4":"fabd43b2a6d9cdd3","VIN_BUS:5":"1ed7d0325287c246","VIN_BUS:6":"a6c36b4d3c7dd0db","VIN_LOCAL:0":"8091fe1a3b78d1bd","VIN_LOCAL:1":"5562fd8178e01311","VIN_LOCAL:2":"61e40956ea1822a4","INPUT_G:0":"fbddaf7704359bd6","INPUT_G:1":"341916bbee677c38","REG_G:0":"c5be6500fe45c2ab","REG_V33:0":"0d10906ad07c592e","REG_V33:1":"6e92d55911e4d56c","REG_V33:2":"0bf0b4d5795e7e6d","BULK_G:0":"796598291dce8880","BYPASS_V:0":"5adeca67716ca3e1","BYPASS_V:1":"5ef7e83568567bde","BYPASS_V:2":"470dfac26ad05533","MCU_V:0":"5ad35db57258d41b","MCU_G:0":"b8a8d7867e482c46","MCU_G:1":"5ece8c8473b856da","BYPASS_G:0":"de3fb69b12cbfdde","V33_PHOTO:0":"66db45f039f77290","V33_PHOTO:1":"0a981fb8825c00bb","V33_PHOTO:2":"edf036d852dd98cd","RST_PIN:0":"a0d1703d2f917a85","RST_JUMP:0":"d92cf3d37da4da84","RST_JUMP:1":"9ebefb5894e1b081","RST_C:0":"c1c015654fe554d4","RST_C:1":"d51c1b6987f6c31b","RST_CORE:0":"e68ecdecda2d7d11","RST_CORE:1":"b10a4dbed69fdf16","VREF_CORE:0":"e26a7f32ff5e8b91","VREF_CORE:1":"3fad7b78d8312e8e","VREF_CORE:2":"0b02216308db3155","DIO_CORE:0":"3b6f28c4d1175afd","DIO_CORE:1":"5d2193ff1d7b2d55","DIO_CORE:2":"aabf81bf7902d52c","CLK_CORE:0":"4dd41ed908c3296d","CLK_CORE:1":"f717c2a66d79cc16","CLK_CORE:2":"af8399a807739da0","PROBE_V:0":"d2c8a223c79c65a8","PROBE_V:1":"c13a80140f0c6303","PROBE_RST:0":"b093a005b5292b2a","PROBE_RST:1":"6fff8cbfe0aae48c","PROBE_RST:2":"93f453f68f9e3d2a","PROBE_RST:3":"1ffe98fefc8079d5","PROBE_RST:4":"0ea4e3e73a2b759e","PROBE_RST:5":"a01b04da291d2f25","PROBE_DIO:0":"dee4cae43080c6e6","PROBE_DIO:1":"9a24d88cbaf7abc6","PROBE_CLK:0":"91ed47df79345734","PROBE_CLK:1":"67124d26beeee01b","PROBE_G:0":"a320da02f39344e3","PHOTO_MAIN:0":"04c3bdbba767ef6c","PHOTO_MAIN:1":"a6f1320338a05352","PRI_MAIN:0":"d4732878c2c88854","PRI_MAIN:1":"1653abcd1df958f6","PRI_JUMP:0":"b73aa22c1ef15f6e","PRI_PIN:0":"ef3fb23f30383eee","PRI_PIN:1":"ea9653bdb7cb9172","PRI_PIN:2":"986f6cb4b501952b","PRI_C:0":"729002524dbf4946","FILTER_G:0":"f5621f6dd93943bf","FILTER_G:1":"00e49cf438c6cab7","C4_G:0":"6496477166f0b8b9","C4_G:1":"1ebef82ca8c2eead","C4_G:2":"575a03d040c58692","Q1_G1:0":"57f7c931440ab017","Q1_G2:0":"b675eb4f9eb70c75","LED_FEED:0":"62b49e9f1371ee6d","LED_FEED:1":"629a995febdfbfcf","LED_FEED:2":"071f71bb93030d03","LED_JUMP:0":"5654a1505d852ae0","LED_JUMP:1":"44a24a033c3867e1","LED_RED:0":"d486ac0b0b7a784e","LED_RED:1":"b4d281ae8381d0fd","LED_GREEN:0":"51ff21dece06b025","RED_K_CORE:0":"35d9ed6300dbbc78","RED_JUMP:0":"0fe3c06ab0ef9c3f","RED_JUMP:1":"8d1f77864c6d4043","RED_FIXED:0":"d3a1b706d1a67de9","RED_FIXED:1":"4976163e9177bdae","GREEN_FIXED:0":"c15cd7b9bde48521","GREEN_FIXED:1":"991a9ca1f7554cd0","GREEN_FIXED:2":"b6b121e465a0b2f5","GREEN_FIXED:3":"2b698d793045ea79","KEY_FIXED:0":"fda91680cf24d077","KEY_FIXED:1":"5eff9be82ec2924d","HAND_D3:0":"6fb66caf58d8c2c3","HAND_D4:0":"93873271152f966f","HAND_RED:0":"dd50e465185a3a40","HAND_RED:1":"20657a22e13ebc01","HAND_GREEN:0":"267a7e626623f5fd","HAND_GREEN:1":"229e27deefc09ba1","HAND_A:0":"bfd0d0828bd0e346","HAND_B:0":"305953c4a677bbd1","HAND_C:0":"6ac9b7a728ba6f75","HAND_D:0":"2f8fd0c80f43e939","FILL/GND_X600_10110_0":"9ad7c0203936eaa6","FILL/GND_X10110_16140_0":"d5dda595b7847fa5","FILL/GND_X16140_28875_0":"e36f4683fc4270bb","FILL/GND_X16140_28875_1":"22976a6657c4b89e","FILL/GND_X28875_35000_0":"8f635c64e15ceb31","FILL/GND_X35000_57400_0":"2d53b6706e77606d"},"known":{"STRING":["19823dbebffbf39e","e8a6ec843f9d6f52","f19b18aeee3e707c","d80693740ff1be52","003736fb910200a8"],"FILL":["ebf66ebcbfe470b2","d4cca06e0a613103","7a10c690a3cd1b66","62b2a08cb6af1785","821f84d0ca0cc544","1149b5d8dc6493f8","9ad7c0203936eaa6","d5dda595b7847fa5","e36f4683fc4270bb","22976a6657c4b89e","8f635c64e15ceb31","2d53b6706e77606d"],"LINE":["e8893f7062766ae0","51343c4ba943072c","5f102406230f6dc4","ed8d001ae7a57be5","6b2e5d8dd1ccea7f","f7ff846a771899ee","345e29418133379f","aaaad6712e60d469","a9da3519a4dc44d3","08b9b8e9cea9dcda","867e9daa9dc9c86e","17e830f77a14b23e","25b4808bbf2084ea","2910152205abf186","15e64177ed3b6e39","0c64e75145547a2d","95f042b0e3515a13","6705c57ceb41d202","703a69aa755a8f90","906f61e90df15102","f007232fd4eba9a6","df5cc8fa84e1a2c0","adb47903e4a11516","eec294ef455954e9","63f47462dee9cd26","9deb2d33e6d48168","dd99a9af65af50cb","1b50d671a5947858","16a5bddf5c7fc509","12dbec7e98ebc8ce","47db62f0fb31549e","998679637b49b6a0","49ff70c9ba7bf46a","fabd43b2a6d9cdd3","1ed7d0325287c246","a6c36b4d3c7dd0db","8091fe1a3b78d1bd","5562fd8178e01311","61e40956ea1822a4","fbddaf7704359bd6","341916bbee677c38","c5be6500fe45c2ab","0d10906ad07c592e","6e92d55911e4d56c","0bf0b4d5795e7e6d","796598291dce8880","5adeca67716ca3e1","5ef7e83568567bde","470dfac26ad05533","5ad35db57258d41b","b8a8d7867e482c46","5ece8c8473b856da","de3fb69b12cbfdde","66db45f039f77290","0a981fb8825c00bb","edf036d852dd98cd","a0d1703d2f917a85","d92cf3d37da4da84","9ebefb5894e1b081","c1c015654fe554d4","d51c1b6987f6c31b","e68ecdecda2d7d11","b10a4dbed69fdf16","e26a7f32ff5e8b91","3fad7b78d8312e8e","0b02216308db3155","3b6f28c4d1175afd","5d2193ff1d7b2d55","aabf81bf7902d52c","4dd41ed908c3296d","f717c2a66d79cc16","af8399a807739da0","d2c8a223c79c65a8","c13a80140f0c6303","b093a005b5292b2a","6fff8cbfe0aae48c","93f453f68f9e3d2a","1ffe98fefc8079d5","0ea4e3e73a2b759e","a01b04da291d2f25","dee4cae43080c6e6","9a24d88cbaf7abc6","91ed47df79345734","67124d26beeee01b","a320da02f39344e3","04c3bdbba767ef6c","a6f1320338a05352","d4732878c2c88854","1653abcd1df958f6","b73aa22c1ef15f6e","ef3fb23f30383eee","ea9653bdb7cb9172","986f6cb4b501952b","729002524dbf4946","f5621f6dd93943bf","00e49cf438c6cab7","6496477166f0b8b9","1ebef82ca8c2eead","575a03d040c58692","57f7c931440ab017","b675eb4f9eb70c75","62b49e9f1371ee6d","629a995febdfbfcf","071f71bb93030d03","5654a1505d852ae0","44a24a033c3867e1","d486ac0b0b7a784e","b4d281ae8381d0fd","51ff21dece06b025","35d9ed6300dbbc78","0fe3c06ab0ef9c3f","8d1f77864c6d4043","d3a1b706d1a67de9","4976163e9177bdae","c15cd7b9bde48521","991a9ca1f7554cd0","b6b121e465a0b2f5","2b698d793045ea79","fda91680cf24d077","5eff9be82ec2924d","6fb66caf58d8c2c3","93873271152f966f","dd50e465185a3a40","20657a22e13ebc01","267a7e626623f5fd","229e27deefc09ba1","bfd0d0828bd0e346","305953c4a677bbd1","6ac9b7a728ba6f75","2f8fd0c80f43e939"],"VIA":["c49d6a648c601043","5000f5c1de937b2d","6c4c357c69af79d5","f4b00a9e69b89c87","7bafa5b42ec9b258","50225a798e65577a","5a3d69216addf304","3452f7ff16b24b90","247aec1997cd274a","bd1c5631ee8e7690","a8395586b125cefe","93b59a0cd6c96e4a","16b71794305d4f0d","f95bdb178ab43582","113974c7bc251f96","65a911efc38efc26","40b1158c8dc0408e","67d29aa677521df8","9759948a5c94be9b","46f5c8922c0ad544","d9088cc91c663667","8fd79da831443b07"],"POLY":["c5ae57c29a9a5d3d","f0fff9227c5b5ba9","eb03058c24ccb973","1bef080042f4d022","597bd1b25151b13b","2406b1fb7ba48cfc","eb76fa8e53865e28","64551065b8d83e99","846c41c360155471","01a472dc15ca4faf","903a746e2cfa6a6a","7b7816a29f862103","20cda2ea40e21356"]}};
const a=__CLI__.args;
const initial=await eda.dmt_Project.getReadyState(a.project);
const ready=await eda.dmt_Project.waitForReady(a.project,15000);
if(ready!==true) throw Error("target project not ready");
const project=(await eda.dmt_Project.getCurrentProjectInfo())?.uuid;
const pcbs=await eda.dmt_Pcb.getAllPcbsInfo();
if(!project||pcbs?.length!==1||pcbs[0].uuid!==a.pcb||pcbs[0].name!==a.title||pcbs[0].parentProjectUuid!==project)
  throw Error("PCB identity or project mismatch");
const tab=await eda.dmt_EditorControl.openDocument(a.pcb);
if(tab!==a.pcb+"@"+project||!(await eda.dmt_EditorControl.waitForDocumentReady(tab,15000)))throw Error("tab not ready");
const current=await eda.dmt_Pcb.getCurrentPcbInfo();
if(current?.parentProjectUuid!==project||current?.uuid!==a.pcb||current?.name!==a.title)throw Error("wrong active PCB");
const read=async()=>(await eda.pcb_PrimitiveComponent.getAll()).map(c=>{
  const pads=c.getState_Pads();
  return {
    ref:c.getState_Designator(),id:c.getState_PrimitiveId(),name:c.getState_Name(),
    unique:c.getState_UniqueId(),mpn:c.getState_ManufacturerId(),supplier:c.getState_SupplierId(),bom:c.getState_AddIntoBom(),
    locked:c.getState_PrimitiveLock(),device:c.getState_Component()?.uuid,fp:c.getState_Footprint()?.uuid,
    pads:pads.map(p=>p.padNumber),padNets:pads.map(p=>({padNumber:p.padNumber,net:p.net})),
    position:[c.getState_Layer(),c.getState_X(),c.getState_Y(),c.getState_Rotation()],other:c.getState_OtherProperty()
  };
}).sort((x,y)=>x.ref.localeCompare(y.ref));
const parts=await read();
const ref=(list,name)=>list.find(p=>p.ref===name);
if(parts.map(c=>c.ref).sort().join()!==a.refs.slice().sort().join()) throw Error("unexpected board contents");
const common={initial,project,ready,tab,current,parts,revision:a.revision,variant:a.variant,mode:"worklight",action:a.action,plan_sha256:a.plan_sha256};
const boards=await eda.dmt_Board.getAllBoardsInfo();
let boardName;
if(a.action==="attach"){
 if(boards.length||parts.some(c=>c.bom!==(c.ref!=="J2"))||!ref(parts,'J1').locked)throw Error("initial seed");
 boardName=await eda.dmt_Board.createBoard(a.sch,a.pcb);
 if(!boardName||!await eda.dmt_Project.waitForReady(a.project,15000))throw Error("Board creation");
}else{
 if(boards.length!==1||boards[0].uuid!==a.board)throw Error("Board mismatch");
 boardName=boards[0].name;
}
const board=await eda.dmt_Board.getBoardInfo(boardName);
if(board?.schematic?.uuid!==a.sch||board?.pcb?.uuid!==a.pcb||board.parentProjectUuid!==project)throw Error("Wrong board");
const info=await eda.dmt_Schematic.getSchematicInfo(a.sch);
if(info?.uuid!==a.sch||info.parentProjectUuid!==project||info?.page?.length!==1||info.page[0].uuid!==a.page||info.page[0].parentSchematicUuid!==a.sch)throw Error("unexpected sheet tree");
const pageTab=await eda.dmt_EditorControl.openDocument(a.page);
if(pageTab!==a.page+'@'+project||!(await eda.dmt_EditorControl.waitForDocumentReady(pageTab,15000)))throw Error("wrong page or not ready "+pageTab);
const pageInfo=await eda.dmt_Schematic.getCurrentSchematicPageInfo();
if(pageInfo.uuid!==a.page||pageInfo.parentSchematicUuid!==a.sch)throw Error("unexpected sheet selection");
const settle=async()=>{
 const result=await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:12000});
 if(!result?.ok)throw Error("SCH consistency "+JSON.stringify(result));
 return result;
};
const stable=await settle();
const get=async()=>{
 const detail=[];
 for(const c of await eda.sch_PrimitiveComponent.getAll("part")){
  const id=c.getState_PrimitiveId();
  const pads=await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(id);
  detail.push({ref:c.getState_Designator(),id,mpn:c.getState_ManufacturerId(),supplier:c.getState_SupplierId(),bom:c.getState_AddIntoBom(),
    pcb:c.getState_AddIntoPcb(),unique:c.getState_UniqueId(),sym:c.getState_Symbol(),fp:c.getState_Footprint(),
    other:c.getState_OtherProperty(),position:[c.getState_X(),c.getState_Y()],
    pins:pads.map(p=>typeof p.getState_PinNumber==="function"?{number:p.getState_PinNumber(),name:p.getState_PinName(),x:p.getState_X(),y:p.getState_Y(),angle:p.getState_Rotation(),noConnect:p.getState_NoConnected()}:p)});
 }
 return detail.sort((x,y)=>x.ref.localeCompare(y.ref));
};
const before=await get();
const wires=(await eda.sch_PrimitiveWire.getAll()).map(w=>({id:w.getState_PrimitiveId(),line:w.getState_Line(),net:w.getState_Net()}));

const issues=[];
const attempt=async (name,fn)=>{try{return await fn()}catch(e){issues.push({name,error:String(e)});return null}};
const requireValue=(x,msg)=>{if(!x)throw Error(msg);return x};
let schSaved=null,pcbSaved=null,imported=null;
if(a.action!=="capture"){
  schSaved=await eda.sch_Document.save();
  requireValue(schSaved===true,"SCH save");
}
const settled=await settle(),details=await get();
const sheetNetlist=await attempt("sheetNetlist",()=>eda.sch_Netlist.getNetlist("JLCEDA"));
const files=[];
async function collect(key,f){
  if(!f?.size)throw Error("empty "+key);
  files.push({key,name:f.name,type:f.type,size:f.size,data:Array.from(new Uint8Array(await f.arrayBuffer()))});
}
if(a.action==="capture"){
 for(const key of ["JLCEDA","Protel2"])await collect(key,await eda.sch_ManufactureData.getNetlistFile("nets",key));
}
const schDrc=await eda.sch_Drc.check(true,false,true);
const schStrict=await eda.sch_Drc.check(true,false,false);
if(!await eda.dmt_EditorControl.activateDocument(tab))throw Error("activate PCB");
const active=await eda.dmt_Pcb.getCurrentPcbInfo();
if(active?.parentProjectUuid!==project||active.uuid!==a.pcb||active.parentBoardName!==boardName)throw Error("not active PCB");
const pcbBefore=await read(),listBefore=await eda.pcb_Net.getNetlist("JLCEDA");
const readLines=async()=>(await eda.pcb_PrimitiveLine.getAll()).map(l=>({
 id:l.getState_PrimitiveId(),net:l.getState_Net(),layer:l.getState_Layer(),width:l.getState_LineWidth(),
 start:[l.getState_StartX(),l.getState_StartY()],end:[l.getState_EndX(),l.getState_EndY()],locked:l.getState_PrimitiveLock()}));
const readFills=async()=>(await eda.pcb_PrimitiveFill.getAll()).map(f=>({
  id:f.getState_PrimitiveId(),net:f.getState_Net(),layer:f.getState_Layer(),
  points:f.getState_ComplexPolygon().getSource(),fillMode:f.getState_FillMode(),
  width:f.getState_LineWidth(),locked:f.getState_PrimitiveLock()}));
const readVias=async()=>(await eda.pcb_PrimitiveVia.getAll()).map(v=>({
  id:v.getState_PrimitiveId(),net:v.getState_Net(),x:v.getState_X(),y:v.getState_Y(),
  holeDiameter:v.getState_HoleDiameter(),diameter:v.getState_Diameter(),viaType:v.getState_ViaType(),
  blind:v.getState_DesignRuleBlindViaName(),locked:v.getState_PrimitiveLock(),expansion:v.getState_SolderMaskExpansion()}));
const readNotes=async()=>(await eda.pcb_PrimitiveString.getAll()).map(t=>({
 id:t.getState_PrimitiveId(),layer:t.getState_Layer(),text:t.getState_Text(),x:t.getState_X(),y:t.getState_Y(),
 angle:t.getState_Rotation(),height:t.getState_FontSize(),font:t.getState_FontFamily(),width:t.getState_LineWidth(),align:t.getState_AlignMode(),
 reverse:t.getState_Reverse(),mirror:t.getState_Mirror(),locked:t.getState_PrimitiveLock()}));
const readOutline=async()=>(await eda.pcb_PrimitivePolyline.getAll()).map(p=>({
 id:p.getState_PrimitiveId(),layer:p.getState_Layer(),net:p.getState_Net(),points:p.getState_Polygon().getSource(),width:p.getState_LineWidth(),locked:p.getState_PrimitiveLock()}));
const linesBefore=await readLines(),outlineBefore=await readOutline(),notesBefore=await readNotes();
const viasBefore=await readVias(),fillsBefore=await readFills();
if(a.sync){
  imported=await eda.pcb_Document.importChanges(undefined,true);
  requireValue(imported===true,"import changes rejected");
}
const applied=await read();
requireValue(applied.map(c=>c.ref).sort().join()===a.refs.slice().sort().join(),"import ref mismatch");
requireValue(ref(applied,"J1")?.locked===true,"J1 lock");
const stage={...common,boardName,board,active,info,pageTab,pageInfo,stable,settled,before,details,wires,sheetNetlist,
  schSaved,pcbBefore,listBefore,imported,applied,linesBefore,outlineBefore,notesBefore,viasBefore,fillsBefore,schDrc,schStrict};
let touched=[],mapping=typeof priorMapping!=="undefined"?priorMapping:{};

const mm=m=>Number((m/0.0254).toFixed(7));
const xy=a=>a.map(mm);
const toPoly=path=>eda.pcb_MathPolygon.createPolygon([...xy(path[0]),"L",...path.slice(1).flat().map(mm)]);
const toFill=s=>s.circle?eda.pcb_MathPolygon.createPolygon(["CIRCLE",...xy(s.circle.slice(0,2)),mm(s.circle[2])-0.1]):toPoly(s.points);
let operation;
const put=(row,native)=>{
  requireValue(native,"empty returned object "+row.key);
  const id=native.getState_PrimitiveId();
  requireValue(!!id && (!row.id || id===row.id),"changed ID "+row.key);
  mapping[row.key]=id;
  touched.push({key:row.key,id,requested:row.op,kind:row.kind});
};
const types={LINE:eda.pcb_PrimitiveLine,VIA:eda.pcb_PrimitiveVia,FILL:eda.pcb_PrimitiveFill,STRING:eda.pcb_PrimitiveString,POLY:eda.pcb_PrimitivePolyline};
const groups={LINE:linesBefore,VIA:viasBefore,FILL:fillsBefore,STRING:notesBefore,POLY:outlineBefore};
for(const [kind,rows] of Object.entries(groups)){
 const ids=rows.map(x=>x.id).sort();
 requireValue(ids.join()===job.known[kind].slice().sort().join(),"existing object mismatch "+kind);
}
mapping={...job.previous};
try{
 for(const r of job.parts){
  operation="component "+r.ref;
  const c=ref(applied,r.ref);
  if(!c||c.locked||c.id!==r.id||c.position[0]!==1||Math.abs(c.position[1]*0.0254-r.start[0])>0.0015||
    Math.abs(c.position[2]*0.0254-r.start[1])>0.0015)throw Error("baseline "+JSON.stringify(c));
  const cmd={x:mm(r.target[0]),y:mm(r.target[1]),primitiveLock:r.lock};
  const res=await eda.pcb_PrimitiveComponent.modify(c.id,cmd);
  requireValue(res?.getState_PrimitiveId()===c.id,"position update");
  touched.push({...r,requested:"modify",kind:"COMPONENT"});
 }
 for(const r of job.steps){
  operation=r.op+" "+r.kind+" "+r.key;
  const ids=groups[r.kind].map(o=>o.id);
  if(r.op!=="create"){
    const orig=groups[r.kind].find(o=>o.id===r.id);
    requireValue(orig && !orig.locked && mapping[r.key]===r.id,"cannot touch locked or changed object");
  }
  if(r.op==="delete"){
   requireValue(await types[r.kind].delete([r.id]),"delete refused");
   delete mapping[r.key];
   touched.push({key:r.key,id:r.id,requested:r.op,kind:r.kind});
  }else if(r.op==="modify"){
   if(r.kind==="LINE"){
    const [startX,startY]=xy(r.start),[endX,endY]=xy(r.end);
    put(r,await types.LINE.modify(r.id,{startX,startY,endX,endY,lineWidth:mm(r.width),primitiveLock:r.lock}));
   }else if(r.kind==="STRING"){
    const [x,y]=xy(r.center);
    put(r,await types.STRING.modify(r.id,{x,y,primitiveLock:r.lock}));
   }else if(r.kind==="FILL"){
    put(r,await types.FILL.modify(r.id,{complexPolygon:toFill(r),primitiveLock:r.lock}));
   }else if(r.kind==="POLY"){
    put(r,await types.POLY.modify(r.id,{polygon:toPoly(r.points),primitiveLock:r.lock}));
   }else throw Error("unsupported modify kind "+r.kind);
  }else if(r.op==="create"){
   requireValue(!mapping[r.key],"duplicate key "+r.key);
   if(r.kind==="LINE"){
    const [x,y]=xy(r.start),[u,v]=xy(r.end);
    put(r,await types.LINE.create(r.net,r.layer,x,y,u,v,mm(r.width),r.lock));
   }else if(r.kind==="STRING"){
    const [x,y]=xy(r.center);
    put(r,await types.STRING.create(3,x,y,r.text,"default",mm(r.height),mm(r.width),5,0,false,0,false,r.lock));
   }else if(r.kind==="POLY"){
    put(r,await types.POLY.create("",r.layer,toPoly(r.points),r.width?mm(r.width):5,r.lock));
   }else if(r.kind==="FILL"){
    put(r,await types.FILL.create(r.layer,toFill(r),r.net,0,0.2,r.lock));
   }else if(r.kind==="VIA"){
    put(r,await types.VIA.create(r.net,mm(r.x),mm(r.y),mm(r.hole),mm(r.diameter),0,null,
         {topSolderMask:-20,bottomSolderMask:-20},r.lock));
   }else throw Error("unsupported new kind "+r.kind);
  }else throw Error("unknown edit step");
 }
}catch(e){throw Error(operation+" "+e.message+" "+e.stack)}

if(a.action!=="capture"){
 pcbSaved=await eda.pcb_Document.save();
 requireValue(pcbSaved===true,"PCB save");
}
const after=await read();
const silk=[],hiddenAttributes=[],detail=[];
for(const c of after){
 const contacts=await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(c.id);
 requireValue(Array.isArray(contacts)&&contacts.length>0,"missing pads "+c.ref);
 for(const pin of contacts){
   const view={ref:c.ref,id:pin.getState_PrimitiveId(),number:pin.getState_PadNumber(),layer:pin.getState_Layer(),
     center:[pin.getState_X(),pin.getState_Y()],net:pin.getState_Net(),shape:pin.getState_Pad(),
     rotation:pin.getState_Rotation(),expansion:pin.getState_SolderMaskAndPasteMaskExpansion(),
     hole:pin.getState_Hole(),offset:[pin.getState_HoleOffsetX(),pin.getState_HoleOffsetY()],
     plated:pin.getState_Metallization(),relativeAngle:pin.getState_HoleRotation(),
     special:pin.getState_SpecialPad(),padType:pin.getState_PadType(),
     parent:pin.getState_ParentComponentPrimitiveId()};
   if(typeof pin.getState_PrimitiveLock==="function")view.locked=pin.getState_PrimitiveLock();
   if(view.hole&&!view.plated)(c.locators??=[]).push(view);
   else detail.push(view);
 }
 for(const v of await eda.pcb_PrimitiveAttribute.getAll(c.id)){
   const visible=v.getState_ValueVisible()||v.getState_KeyVisible();
   if(!visible&&v.getState_Key()!=="Designator")continue;
   (visible?silk:hiddenAttributes).push({ref:c.ref,id:v.getState_PrimitiveId(),key:v.getState_Key(),text:v.getState_Value(),visible,
     x:v.getState_X(),y:v.getState_Y(),rotation:v.getState_Rotation(),align:v.getState_AlignMode(),
     height:v.getState_FontSize(),width:v.getState_LineWidth(),layer:v.getState_Layer(),locked:v.getState_PrimitiveLock()});
 }
}
const pcbList=await eda.pcb_Net.getNetlist("JLCEDA");
const lines=await readLines(),outline=await readOutline(),notes=await readNotes(),copper=await readFills();
const viaExpansion={},vias=(await readVias()).map(({expansion,...v})=>{viaExpansion[v.id]=expansion;return v});
const marks=(await eda.pcb_PrimitiveArc.getAll()).map(t=>t.getState_PrimitiveId());
const layerReadings=await eda.pcb_Layer.getAllLayers();
const regions=await attempt("regions",async()=>(await eda.pcb_PrimitiveRegion.getAll()).map(r=>({
  id:r.getState_PrimitiveId(),type:r.getState_RuleType(),layer:r.getState_Layer(),points:r.getState_ComplexPolygon().getSource(),
  name:r.getState_RegionName(),width:r.getState_LineWidth(),locked:r.getState_PrimitiveLock()})));
const rules={
 currentName:await attempt("currentName",()=>eda.pcb_Drc.getCurrentRuleConfigurationName())??null,
 defaultName:await attempt("defaultName",()=>eda.pcb_Drc.getDefaultRuleConfigurationName())??null,
 config:await attempt("ruleConfig",()=>eda.pcb_Drc.getCurrentRuleConfiguration())??null,
 nets:await attempt("netRules",()=>eda.pcb_Drc.getNetRules()),
 pairs:await attempt("netByNetRules",()=>eda.pcb_Drc.getNetByNetRules()),
 regions:await attempt("regionRules",()=>eda.pcb_Drc.getRegionRules())
};
const ratlineStatus=await eda.pcb_Document.getCalculatingRatlineStatus();
const preRefresh=await eda.pcb_Document.getRatlines({limit:500});
const refresh=ratlineStatus==="active"&&a.action!=="capture"?await eda.pcb_Document.startCalculatingRatline():null;
const settledRatlines=await eda.pcb_Document.getRatlines({limit:500});
const drc=await eda.pcb_Drc.check(true,false,true);
const pcbStrict=await eda.pcb_Drc.check(true,false,false);
const ratlines=await eda.pcb_Document.getRatlines({limit:500});
const repeatDrc=await eda.pcb_Drc.check(true,false,true);
const repeatStrict=await eda.pcb_Drc.check(true,false,false);
const repeatedRatlines=await eda.pcb_Document.getRatlines({limit:500});
if(ratlines.hasMore)throw Error("incomplete ratline page");
if(a.action==="capture"){
 const fields=['Designator','Manufacturer Part','Footprint','Name','Supplier Part','Add into BOM','EMR_Fitted','EMR_Revision','Value','EMR_CandidateSKU'];
 const columns=['No.','Quantity',...fields].map((property,i)=>({property,group:property==='Designator'?'Yes':'No',orderWeight:20-i}));
 await collect("default",await eda.pcb_ManufactureData.getBomFile("default","csv"));
 await collect("bom",await eda.pcb_ManufactureData.getBomFile("bom","csv",undefined,undefined,['No.','Quantity'],fields,columns));
 await collect("pnp",await eda.pcb_ManufactureData.getPickAndPlaceFile("pnp.csv","csv","mm"));
 await collect("mil",await eda.pcb_ManufactureData.getPickAndPlaceFile("mil.csv","csv","mil"));
 await collect("gerber",await eda.pcb_ManufactureData.getGerberFile("gerber.zip",false,"mm",
   {integerNumber:4,decimalNumber:5},{metallicDrillingInformation:true,nonMetallicDrillingInformation:true,drillTable:true,flyingProbeTestingFile:true}));
}
const last=await eda.dmt_Pcb.getCurrentPcbInfo();
requireValue(last?.uuid===a.pcb&&last.parentProjectUuid===project,"PCB changed");
return {...stage,pcbStrict,notes,marks,viaCount:vias.length,viaExpansion,vias,copper,pcbSaved,touched,mapping,after,silk,hiddenAttributes,
 lines,outline,pcbList,detail,drc,ratlines,files,layerReadings,regions,rules,issues,ratlineStatus,preRefresh,refresh,settledRatlines,repeatDrc,repeatStrict,repeatedRatlines};
