"""Return reviewed direct assertions without treating reification as a domain fact."""
from dataclasses import dataclass
import hashlib
import json

RDF = 'http://www.w3.org/1999/02/22-rdf-syntax-ns#'
STANDARD_PREFIXES = {'rdf': RDF, 'rdfs': 'http://www.w3.org/2000/01/rdf-schema#',
                     'owl': 'http://www.w3.org/2002/07/owl#', 'xsd': 'http://www.w3.org/2001/XMLSchema#'}
XSD_STRING = 'http://www.w3.org/2001/XMLSchema#string'
OCCURRENCE_PREFIX = 'urn:engineering-skills:fact-attestation:'
TRIPLE = (
    ('iri', 'http://www.w3.org/2000/01/rdf-schema#isDefinedBy'),
    ('iri', RDF + 'type'),
    ('iri', 'http://www.w3.org/2002/07/owl#AnnotationProperty'),
)


@dataclass(frozen=True)
class SourcePin:
    alias: str
    triple: tuple
    issuer: str
    title: str
    revision: str
    url: str
    locator: str
    sha256: str
    validity: tuple = (None, None)
    raw_sha256: str | None = None

    def occurrence_id(self):
        # Local IDs can change. The reviewed triple, source, locator and scope identify the occurrence.
        parts = (self.alias, self.triple, self.issuer, self.title, self.revision, self.url,
                 self.locator, self.sha256, self.validity)
        if self.raw_sha256 is not None:
            parts += (self.raw_sha256,)
        digest = hashlib.sha256(json.dumps(parts, ensure_ascii=True, separators=(',', ':')).encode()).hexdigest()
        return OCCURRENCE_PREFIX + digest


# Each pin follows a byte and RDF/XML locator check against the tracked source register.
REVIEWED_SOURCES = (
    SourcePin('ontology-engineering', TRIPLE, 'W3C OntoLex Community Group',
              'Lexicon Model for Ontologies - Core', 'Final Community Group Report 2016-05-10',
              'http://www.w3.org/ns/lemon/ontolex', 'OC-S015-ontolex.owl:78',
              'b4265ab8bf1fc61dc413ed3eb6c70b951cb69c76c406a6f4bfef7684acf014ee'),
    SourcePin('ontology-engineering', TRIPLE, 'W3C', 'OC-S021-prov-o', 'Recommendation 2013-04-30',
              'http://www.w3.org/ns/prov#', 'OC-S021-prov-o.owl:120',
              '02a4d7409ee3e1f697a04e4980d8d208a847cc7fa5180ca0d187540abb66919f'),
)

# Original lexical RDF terms key the two exact source locators. Hashes keep the
# locator index independent of storage IDs and avoid repeating source text here.
SKOS_LOCATORS = {
    '005a92c98e1a2281b70a502f82fa6f2d3be364f36637d79bf967a198e16a4917': (114, 117),
    '0081a5be25695e580310d9d39863973ac24f0185e0b3775123580324375ee2e8': (324, 327),
    '00b0a8b0036a3261cac9174255b36cef7887ed9887a37cdb99abe6276e86cbc3': (62, 65),
    '0102814e4714771f0bdcb0d71a731ab6c3cfaed843045c06e75f5294d30971ec': (293, 296),
    '027baea5d72b049eda4421d48105280755b62419d18d903c0fadae0ad970983d': (173, 176),
    '05a835077093b301d38ef535ebc0147f2553d05d305c155b982b54dbebb7b10c': (99, 102),
    '05c65647ddd54e4ef061fd48dc27e2bb2bcb1104a027bc509ba7a4e21bf507a2': (173, 176),
    '064d3985dd53ea81bf25ec1caeb7207d540bbd5ea0666007b1588fdcf44fce7a': (278, 281),
    '067db963294665a7261fc22d816dc127551a3aebfd140d731267e70392e93c86': (452, 455),
    '06fd752edf283be645c2ffe419260bc637d07091f0574cc8815aab54a78d8d5c': (378, 381),
    '0722b55fe5f4e1fb6602fafc200579b39054615a818c4ab6448ec029d0758b1d': (84, 87),
    '0b37af883bf8d66aece4055a301a1c336fedb571c6fae7689258b96b6a2c29ee': (420, 423),
    '0d870eea0188894d16fcc3ff4741703826ddfbea839caf60e003bf08e7ccd1d1': (360, 363),
    '0da13feea5cd99169bf4b5b19a4d563482e6c2e79e0f9e377a9522864c8e8a05': (249, 252),
    '0fa5c471c915264222501117cb9d0d61067a7f95aefd4bc46a7a3dd78f7b4de1': (148, 151),
    '0fef31a94b7fdd117c383e625f8c586fe462341731ea8d5c34a245571a5e7575': (163, 166),
    '147037c844362585fd121304a0213b30172929a42e892581f87d4a9bfcc19285': (278, 281),
    '14b410875d939a8b9e1c9c5aab49bd87f11966a2387a6179471d7745a759b372': (420, 423),
    '14c37bd7dc86f185160a9ac73c4537cf44d97d459cb6f0158d92a9a8c839485b': (293, 296),
    '15188158f391bcb64580284586032aeb32df09e2b4e05daf0d294516304784a1': (405, 408),
    '167b477c6be442a2df891ad3361182c3ac9c4ac2d26961479baf35f86c295098': (390, 393),
    '18d7d72be8552d7ff3d6f885acb15ed7170c6317341c3beca067c2a445c0df75': (163, 166),
    '1a356f7f5aafa3ffef6a6674c116f4b462080f5b53f06e050891bfba2953b780': (263, 266),
    '1a66af6a34bee0c5ab8288cc2bd06b7650559b2d1eb36f112385061a2e943f85': (293, 296),
    '1c272744ca4a3952e25357de8de1c36ab7157453c563b01993622b069ff5cadb': (435, 438),
    '1c3c736ae0e85f10de857d0a49c41911839b6966ea5dd6918af4bfa955916587': (435, 438),
    '1d603bc4723734afcc07394568d61f97ac5069205c8adf58ffe6100ebe9ab2a6': (405, 408),
    '1f2a36c03f8502ee01ec2f258c8bd27e45c77ec933777f0918fa9fb29bb7d0ca': (39, 42),
    '203aa5cc695800548fdbb68670679d6d5e2c7db2e2cbec1fd082618fa34bc087': (183, 186),
    '24991904b372f12f5cc8f0711b820b45ad9609ddc66ad7602944fb17d7970d6b': (72, 75),
    '25344e463cda558b946757685c1feb6c12cfcb72f30798bd48d2ce9a0e7e28cc': (308, 311),
    '261120121fac8500ecbc5ccc90b0c12149b1a5f6c5a7f64d8924c9037d21d108': (308, 311),
    '28e1d6386ee38eb952cc649d0481943179a785a20858c664eff05bf80513e991': (293, 296),
    '2a36b66f2ee80d7455323781cf8fe6eaa25d2c7eda53dad334c7cc09a6d563cb': (132, 135),
    '2a77f5b345050b9a4d1ea0c7c58563280f385ca689dc10ea93b55a246eb27625': (278, 281),
    '2feaa3b002b0f27c42f404a74077b6fda476fd3f64b8c48b700668ad1fc8165e': (173, 176),
    '32893d1d66655406ff25e4a64dfc4a148c0c3b8c1d2c522d8ee8a52034ca90c9': (263, 266),
    '3362cc91e3e0144417c0ac74145e82c199d230dfae53c861dc9dd702ca7b2b00': (216, 219),
    '3673a3238b52c588612d479836548679682759daf0d010cd9b9a328985f9cc4d': (84, 87),
    '368585f42d274aec822a602bc96e6c5941a3717ea516f883b2459d01354b04f3': (360, 363),
    '370962ea0d073b406f216843d7cef35238663bba36a1e9ce6c72654f652c342a': (405, 408),
    '39ea0ed3aa561a3d254899da467362f9a61607d3a6842b1737fa3b5f5e4533ad': (227, 230),
    '3bf4335e952cf150d06180adcca3c72b2ce2c54a09bc8fb807fa69b51db23800': (227, 230),
    '3d0ce6550f3b5a2b60da68d96dd13f081908d7bd04ac58517de241d98a35040a': (249, 252),
    '3e0286320d0fe4a4b860817179b38bec81ce1a4122c83943881ddd9ff1a7fece': (99, 102),
    '3e5a5546b73a7dcb8de54a3db41978195d209a39bedfb7139cea135ce885efe6': (183, 186),
    '40e3becc811c93cbd50d218bbf37ec66bdb8e4f3c357e1e7d59f389d72ff235a': (340, 343),
    '417694bd5e81a5153e10035bfc2d8b143df22193627d32c8a8103f4bfa31623b': (435, 438),
    '4261ca9f150db26755423339b851f17048f7212b32fe7b684058ce51e9e5f7aa': (114, 117),
    '428ac5480478f706531c053cee7ff3f6dce4e142b9e13f7f3f17484a480c4bb8': (114, 117),
    '4743c9af8350c3bc54a5e32013a9b1f91b3c506bc97c6d6737ec328cd6e0dbb1': (238, 241),
    '4bfaf6020fab372969bf70fd57458c70fbe86d55d1985c4d046e71b8e81a7f55': (132, 135),
    '4ca924f1dd754c9db31c760afcbf46f55e097ef5378c43138769ed9a75ced191': (50, 53),
    '4d2d7a836e72f09c228c0872e7647b455dfdd958703e05132769e2fb655758da': (420, 423),
    '4efc257f340aaf5d56ade30549abaf58ec9fd2fc875007f1667205c0559b4e30': (148, 151),
    '4fc19fa89da293ba58d2451c523832a849676476d794707f540badc4ad68a898': (324, 327),
    '4fe6aeaa71206af579118f63bc9dcf7539eb9aae9b19442136aeb03ad47b29a3': (132, 135),
    '51a8218712b609efea7863c345327f4efabac26d8038ba8780598a62cf3cf45e': (132, 135),
    '51fda9a670c511b0d88655a5e0e670ad55ed0cc2acf91f9c0ac5f30304230092': (205, 208),
    '564b676b75c65ddfac674e6728556c0ddf526e694bf1b8342d94574ef94733ab': (132, 135),
    '587d40ddc26d046b4a558a3276c35f6bf5f79807e423f2785a00d54337852c47': (390, 393),
    '5970c26d52b07f383af50fe6e2b9e9e2d160168f26057b3c983f7732e32fb015': (183, 186),
    '59cc8f88212d1ef9cc09b4dc1657de07f88554f517c2b6c1b2fb2dcd11e64e44': (50, 53),
    '5ac87f661fb5fb735f14092c00b28e325b941aa3e803580b2dbd3a7894a5a0de': (308, 311),
    '5b5744c1d098f626a8c3e8c347698ead41f7e02304bacd77e03b84bb85698d44': (148, 151),
    '5b85e59d4b8b5177595c1ffe8c3669365c4b4043bfbc402376c3c84192281ce7': (360, 363),
    '5e2bab8a553d5eaec565244babe6416d752017688b0cc6a3181b30ef737edef6': (340, 343),
    '5edd905324bfd2c1aba983bb56cb18b8f53ea8cd8a14d251e57d096a4a589ab3': (114, 117),
    '60d0dd43917e11d941536b4c1d5b09999d9d3bda5d9fcd82800679b461c72ede': (50, 53),
    '6223d25dc499530a9d2d5a76c6665e336cc13adf7ceed05264e4a4d170e1ac48': (435, 438),
    '62cf8c58f840da7101dfcedf8ae04c3f37d9b2bbca61995539f0eb257aaef7a6': (360, 363),
    '632e642923154dd8e56c526d8de2e0f6e50b8e9b1df175294e8f27b769309437': (50, 53),
    '68cf60c9fc706e654a36729c30e2361a95b0eeb509fefa4cf6915d1f83e82d83': (308, 311),
    '69ff6827b67181b5843d7fa517b4afb079be90b6a77b66569b9c50c1338de61b': (39, 42),
    '6ce00aa356aacb5976132d7aae8347f11276c79073503bf4073b8532fd789cd7': (62, 65),
    '6e5fac3749fa64dcdad6feb9e0c21f7b5bcce23b356e554faa6b62ec657b858d': (293, 296),
    '6f23ba8a43d3e1fbb0a97bf19fbdf038bde9c1acb147c68f8be8feb33a5420c5': (72, 75),
    '6f723b93ac695e4219c019e70b3f31ff4d5bb54c8f40d042d6b4330c382dbbf4': (238, 241),
    '70c8639cecac1c283b4451d65179b9d54a28f20cd0a5222e1535d3b8990aa19e': (84, 87),
    '711ccc752917b0279f08df6c08fbc2c5e4f07ce1b8e10e5a44f0c6de01d4d1a0': (194, 197),
    '72cf78d786b4fe7e598bd4d02e1a2c9e12f4a7fc7132b7c6578b2b942e90e20b': (405, 408),
    '734bde4373ffc9fe7c0ac5f07fdf89365c334eb6145e007d9318354090eb4f56': (420, 423),
    '74139680881df14d5b5d7c81feb1cd7cd39d2666d6d0fb4f2eeea7e50faad249': (205, 208),
    '780e3c545be5cbeda092621d9e96e514ad25338b0a7f098e610549bfdae426f7': (163, 166),
    '78aaeafa2443d82d55a340d21636814bb8449d8f7c169a43226ea97ecc866e8e': (39, 42),
    '818da62e008f7fbb28d47c942be43ce51cd6a4ce5bb6a3f5474a67f040f5c109': (420, 423),
    '83a7d4de5cd04e187978fe81441e6f264720008a8b4414322138f642c87a4e3e': (324, 327),
    '8429007efb7998b1bc2bbdb037ba1d7a167a43fb5638e20a29ea45a17acf9c4a': (340, 343),
    '85ab2b942e9861456f8db90291490b4070da5628d3caafb80d683fb7dc7397fb': (452, 455),
    '886ba7e944552daf860815b0e027db3719c83e4ae0b4a4f1ab3aba8fcf2fab46': (249, 252),
    '8925459e281b72fb80b421672835dec5176af69ef9779d0df41f514bfcca533b': (84, 87),
    '8e1bb9ade814306f66902a166b8f0cb2f15de3492f6d168a4a9278fcfc0be062': (452, 455),
    '90f0c6b07eeed29bb6fc3f67c674912689794726684682707687b54d61f78a67': (194, 197),
    '935ff0de8fb70a9d5416488bb8177ae8cd4a5824790af8a9a85ff0028c10148d': (435, 438),
    '941dd325d5c5522d15dfad23e468f120d3a8610998e35e23c9826fbe1f0691cd': (263, 266),
    '946f67ed0dcbbe0007be5f677e3aca6a773fbc539aa0d1f79639a4370d53c543': (99, 102),
    '961a39a2a9fc46d8f3f7ffae55916a7f0f2cba70493b820bc04d08bc5d368ee3': (148, 151),
    '966d2b0423ef8a1d843edf00164e0a70864768fe86f2096f33ec613c04a3bfea': (238, 241),
    '9b15812cfcd009f5e9a9428f4b4fc87559c86bebf025117be48c83024c52a898': (249, 252),
    '9b3f4a1f702c8d3a6fdafd45e9f8148b1409a826a5788ca6e98494e94adf5b73': (249, 252),
    '9e782d0bd7b1207d63676af685f8971e216e91c95ceda9e8e157c5e90c620239': (205, 208),
    '9e84a1634f71f0baf4aa012ec0f1d319ff5522cfb489265ceb7e1cbd6d814a0a': (114, 117),
    'a22a9640eaf7d0926d94d923907cfd0d78dde7ed263ee4a0efa7a8de31408f7d': (194, 197),
    'a280a788c7d11b12c47056e21dd2e6ce6d56d5cda6d62fe8589104e19ab8d4e6': (435, 438),
    'a33c7576795a8d2436507012fca373e9d6c208a907e7db9fab9398430476c63c': (32, 35),
    'a3adc7e2166f9277c1581d3ec8f4a1d2959d2ff2c42353ef63eae6c814b695af': (84, 87),
    'a3b910fa71f5479a5665585021e1b8b7f944c2120ab3739226c3e6bf46d59e41': (340, 343),
    'a58183319e753012462c03f4c4458c8bdd5eae014098837681e39b7ec5aaa0a2': (390, 393),
    'a581f9c2a038c77c2e18d205b24cd8b5a4894b84bfda423f74c801131fc034e0': (324, 327),
    'a584966fd8d1ec4bfc43b3ffa0e896a19a7681fc6f0d58586c2141516eece622': (32, 35),
    'a77243183418bb6b7d97298079e5f3509ca39b65fb561505a8af3e1fdda6cb5c': (293, 296),
    'a86c68e0ec38ba27a08b514a079dc38c2d69e6f8162cd2e1296e3aba0638b733': (99, 102),
    'ab61249159d986d3d1e820580a6eeed13fa8bf347dd21c7d57112d5370ca782d': (148, 151),
    'ac46fb532407072f592a76035fe88f3a871588add10d4bfa9d3dd2bfb2000feb': (360, 363),
    'ac7fbae0c4f334930d2a5e3bf57f528946641dcebc2708b1e7a89973320a18c7': (50, 53),
    'aed91d503fd9e09ef26f684a180f9ff1a782e013670f28af7a445eee653d5252': (378, 381),
    'aee5924d9e5f2004924c6f8e793375612b517a4ead613e2406d1781715d77b33': (360, 363),
    'b10c6d919de6ba228a3a78538c569b97b4e82450444aa1eb3c31513cff85a906': (183, 186),
    'b1e958bf4252f65df3a0817be3616c37ecb36db453e59aecd23669f18a68fd49': (278, 281),
    'b26c246cd0aaa1d6b5fd6f1fc608b1409cc4f5873d97c475b79b053dd933cadd': (173, 176),
    'b391db8e74965f8eb14c386f1eb20c6794188a605bbccf9c8ac3e0f42799977f': (390, 393),
    'b5867aa6fde60ded97bb3503da8d2c535beaad44e91fa560db93c6e59621d538': (420, 423),
    'b5af0d2c0b3738a5fc1a412f8054c1fb67b1595e5d3ddb1e121525116208bd4a': (84, 87),
    'b95ad6a8b0aeb840d46b48e88a01b24e5d97587152f8f4b9579dec66352a792f': (405, 408),
    'b97592d4892af2d67ace01dcd3d646e0b841e35af1f2a17e69a1165c8299c9a5': (132, 135),
    'ba580142a455bdc55125fa2b537911dd13e4058398397deed5e39dc278527af5': (99, 102),
    'bc2cf8699b44501c0b10bf4dcb69cdcf138e589cd01e910a7c9336696c5948b0': (378, 381),
    'be0e16e93a38346574510bd2cd5ee6f9fee29a1373c79c7f6c759c743fa03d56': (216, 219),
    'c20b0116490a80498e2a6372fa41d23107e83a53b781de4286b0bac306e575bf': (390, 393),
    'c68493bf0bf6aa5a4d57494cd4aaeaf3637f4553e4bdb80cb05c8ea8e214afe5': (249, 252),
    'c7daea79638f554f325a6692e698a72eb3c6ade9fc2a3883da1201fac38bcbb4': (263, 266),
    'c9ca41ec36f3a02d2dc7c5f245a5259d0b241290b42564cc47b2fa5270ccedd2': (205, 208),
    'ca96a6ae6cbc8f9b492b52c5ab599309bcf1bf0d50d1354872bf051a43f8e3f8': (72, 75),
    'cc01391c1b09a90638c1adf491b4ccefa2c963672e3738558b3a59a637ccc81b': (227, 230),
    'cd335d456dc98c32428d2702e6a6f1e99a8bfecb3068cda4adab1921cad297a5': (378, 381),
    'cd97addf3c6e345334fefe52c56fec7cfc343886797a9ac00003475cface7bab': (308, 311),
    'd143971d50edd612870b4b5d65469e5b20cb9045b976cdc85208de9789e93319': (390, 393),
    'd39693c70a4143efe7e93040e86b9dbf1ef3e62443d138a9c4ff52d328697768': (62, 65),
    'd4e12a81c2c9f0b113d5b15ad035aae43deb1c69629a57a0dde8c1b383193265': (452, 455),
    'd556d93ae047cdea1ab61987b35719d49830e71ebcb8b6627baaf07266c1440d': (72, 75),
    'd567219764f32caea8c82dd5012d794121672669fcec4d433dcf60fd1c51e998': (216, 219),
    'd59f08fe48edde8d1ce6f6cd1e70dabfec71d08e426a785e2a58d7646cc1de3c': (216, 219),
    'd7955ca2bf8d4cec189e4af77a38d16bf6e33c88c56188a8b74b5400a9c15909': (405, 408),
    'd7e5812d9679016d81e6203f6af0090c785961e4e40ea1ba339f61f780de311e': (420, 423),
    'dbfb0a305cadb68b1043ff89f8cbe0b7db602817d7c725b5b5856be58acd36bf': (227, 230),
    'dde3c9cfc1e71c1c1d6adeb3fc6c1617dd6313d3df2d8bb1bf90d4dde629878c': (84, 87),
    'de044518ed25b159c674663d6252e6930384f70177c40a177d38b4bdf40bc1d5': (72, 75),
    'de5e28b78948795110c19b1e9ec04afb4588cdc95ef9278071ee4cab2ac945e7': (263, 266),
    'df91d91ba0a5499e0fdbdcbaae534b03f542a61eac96ad5246ad598257c5ba5f': (278, 281),
    'e0d1023372cdf7539d88bde2b6d9f8ab1d77f8448e529795ca94de8bfbfe6c4d': (308, 311),
    'e0e5ea417938c9c165d9027d9b525887df2e12b0d3e233d0fb56c082b407a9bb': (263, 266),
    'e15cc5a1940b3af4fadaa3674eff743d9374995c0dd819e5a5c8017eda097e86': (435, 438),
    'e16cfd453ebcea09d30a3c8d87d59924e0a68221dcdf71856633edd7011cd77b': (278, 281),
    'e1b650e29cd7f9b202741f0dd7d2328708df4cf797ed7dfe71d8b78895d909b2': (39, 42),
    'e1cc46efe74ff54c4161b30ac42dbea2e41a0c0dc449d03dc1944f43235a5a79': (99, 102),
    'e2ba4ad197053e31e1d37d7e012f26bbcfe5b36d78c9fdba55116519fdb3cb77': (324, 327),
    'e39bc65f396c9965d60035c5677d7cb5f73a95d3e86573f11f4a614fb1804ca3': (114, 117),
    'e42a5f5d62f4bb28293db555ed1934963cac3418e266e60407c5c7bccd9c39b5': (194, 197),
    'e4d545a953aab83e4fdaafc2d7772c2eee6c9aeb3f2cac4dac15bd4cb68241be': (163, 166),
    'e7cb1931a8d8a83ba3bab774f1ad3e8f868ea5554aa00d0394076040dd598454': (32, 35),
    'ebe5aede13f5f4a89d314fdeeea92fc9082635a1a689bfd72cda46bf2b607a12': (99, 102),
    'ec9891be4ca6d26f00df11316eae134035c562092b998ca4ee293f491980d749': (148, 151),
    'ed0f940b8183225054f07090703730c782f17baa023b1de1076391acb27380c5': (452, 455),
    'ee2cb492749ccd9c1ceb22ff6a7453e5742fab9b178ddfccfa7a280cfac7dc5d': (360, 363),
    'ee93bbd99d6335e9300418d47132d1ef40caefdc56d1ec698e19184169c9ee04': (263, 266),
    'eea14eebe328135ac52137becee627f897e3977b22aad0cfb085b2e1fbb98852': (62, 65),
    'f134f405601e362fb06613e610da33c96aa27ba2634d882888e2efdbb5871754': (390, 393),
    'f1813c6ab24264ff686c5e6cd3b0549f023125a683094d52186933bc3ac3dd14': (378, 381),
    'f355b3dc098ebd0e4be884bf17ac1d79710808779d4573019db9ac51d38cdc63': (308, 311),
    'f37027eef09af7bbc702a47edd163df65983d63d34e118545bedfa3c9a531c0f': (452, 455),
    'f512e1edab8eb341d3cbb700c9729d88dff363dcd80679a748824db0f181bb95': (278, 281),
    'f5b6d82b6058cd3343d17fc08da3647fbaff03c03c0d8bd81840f69b46708286': (114, 117),
    'f7927ebdfa0b0258edb5d0eb95b45516be5071eeedc66933218fcc5399985465': (293, 296),
    'fa846a2309504f531c2b2ad03b4d72c2f6fdc9dfc998a9a881ff630431aa5938': (378, 381),
    'fb3c5d30078988f4b07caac0bf4772d3ed0d70817e2598bce65346fcaf67bb2b': (99, 102),
    'fbd94cdeeaedd596d4e3684600392de1b42547f4f0b52333928f05640572276d': (324, 327),
    'fd53e21748c5c8aab1eee886233955e49a45755e7bd8cc21cf4d75c1229852d8': (238, 241),
    'fd9e97c41d073e1b257e356854331653cd14cca69008f73a048ef369fd3f39f8': (405, 408),
    'fdc08e13fcfbbf84d1db4e1d08245b7a3ad0fa3fb74ceb5af55509386a106b49': (324, 327),
    'ff7c1606c38542eba8f252775ba9ea3d4d5e36f6409a3ab9adf9344ecf22986b': (435, 438),
    'ffa56b3545dd5ad4dace8c193a5c3eacd99c2513e5537deea112b56ef27e4ff4': (340, 343),
}
SKOS_SOURCES = (
    ('OC-S013-skos-owl1-dl', 'OC-S013-skos-owl1-dl.rdf',
     '6c40895054df0c6584833effc801e1cddc57a04347b617a38efa590ca78a1733'),
    ('SKOS Vocabulary', 'OC-S013-skos.rdf',
     'e79633b8d0564816cee8a99f5c9acf9a0e6fc7257c7209acd684ecad53a89dd6'),
)


def reviewed_skos_pins(triple, alias):
    if alias != 'ontology-engineering':
        return ()
    key = hashlib.sha256(json.dumps(triple, ensure_ascii=True, separators=(',', ':')).encode()).hexdigest()
    lines = SKOS_LOCATORS.get(key)
    if lines is None:
        return ()
    return tuple(SourcePin(alias, triple, 'W3C', title, 'Recommendation 2009-08-18',
                           'http://www.w3.org/2004/02/skos/core', f'{filename}:{line}', sha)
                 for (title, filename, sha), line in zip(SKOS_SOURCES, lines, strict=True))


CITATION_FIELDS = "p.passage_id, s.edition_id, p.locator, d.document_id, d.issuer, d.title, e.revision, e.url"
CITATION_PATH = """
FROM src_source_passage p JOIN document_section s USING(section_id)
JOIN document_edition e USING(edition_id) JOIN source_document d USING(document_id)
"""

CITATION = "SELECT " + CITATION_FIELDS + CITATION_PATH
PINNED_CITATION = CITATION + """
WHERE d.issuer=? AND d.title=? AND e.revision=? AND e.url=? AND p.locator=?
AND EXISTS (
    SELECT 1 FROM src_extraction_record x
    WHERE x.edition_id=e.edition_id AND x.tool='kb/passages.py'
      AND x.arguments='cut --format rdf' AND x.text_sha256=? AND date(x.verified_on)=x.verified_on
)
LIMIT 2
"""

RDF_VOCABULARY_RAW = '93d52b1a5824c7dd6504ca79c16205c0b740a0ba68b7a14952780f52561186a2'
RDF_VOCABULARY_OUTPUT = 'fa1f9a72d55e34da9fcd58cc298cd05f280788d347787aacfa7e9cee9c0a05b9'
RDF_DECLARATION_PINS = tuple(
    SourcePin('ontology-engineering', (('iri', RDF + term), ('iri', RDF + 'type'), ('iri', RDF + 'Property')),
              'W3C', 'The RDF Concepts Vocabulary (RDF)', 'Recommendation 2014-02-25', RDF,
              f'OC-S001-rdf-syntax-ns.ttl:{line}', RDF_VOCABULARY_OUTPUT, raw_sha256=RDF_VOCABULARY_RAW)
    for term, line in (('type', 32), ('subject', 51), ('predicate', 58), ('object', 65),
                       ('value', 90), ('first', 108), ('language', 142))
)
INGESTED_CITATION = "SELECT " + CITATION_FIELDS + ", i.run_id" + CITATION_PATH + """
JOIN src_passage_ingestion i ON i.passage_id=p.passage_id AND i.section_id=p.section_id
  AND i.edition_id=e.edition_id AND i.locator=p.locator AND i.span_sha256=p.span_sha256
JOIN src_ingestion_run r ON r.edition_id=i.edition_id AND r.run_id=i.run_id AND r.output_sha256=i.output_sha256
WHERE d.issuer=? AND d.title=? AND e.revision=? AND e.url=? AND p.locator=?
  AND i.output_sha256=? AND r.raw_sha256=? AND date(r.verified_on)=r.verified_on AND r.span_count>0
ORDER BY i.run_id
"""


def pinned_citations(db, pin):
    args = (pin.issuer, pin.title, pin.revision, pin.url, pin.locator, pin.sha256)
    if pin.raw_sha256 is None:
        return db.execute(PINNED_CITATION, args).fetchall()
    from ingestion import output_discrepancies

    if len(db.execute("SELECT name FROM sqlite_schema WHERE type='table' AND name IN "
                      "('src_ingestion_run','src_passage_ingestion')").fetchall()) != 2:
        return []
    rows = db.execute(INGESTED_CITATION, (*args, pin.raw_sha256)).fetchall()
    return [row for row in rows if not output_discrepancies(db, row['edition_id'], row['run_id'])]


OCCURRENCE_ROWS = """
SELECT predicate, object, object_kind, datatype, language, origin, run_id,
       valid_from, valid_until, passage_id
FROM kb_fact WHERE subject=? LIMIT 5
"""


def iris(db):
    prefixes = dict(db.execute('SELECT prefix,iri FROM kb_namespace'))
    entities = dict(db.execute('SELECT entity_id,iri FROM kb_entity WHERE iri IS NOT NULL'))

    def expand(value):
        if not isinstance(value, str):
            return None
        if value.startswith(('http://', 'https://', 'urn:')):
            return value
        prefix, separator, local = value.partition(':')
        entity = entities.get(value)
        if separator and prefix in prefixes:
            base = prefixes[prefix]
            if prefix in STANDARD_PREFIXES and base != STANDARD_PREFIXES[prefix]:
                return None
            iri = base + local
            return iri if entity is None or entity == iri else None
        return entity

    return expand


def object_term(value, kind, datatype, language, expand):
    if kind == 'entity':
        iri = expand(value)
        return ('iri', iri) if iri and datatype is None and language is None else None
    if kind != 'literal':
        return None
    if language:
        if datatype and expand(datatype) != RDF + 'langString':
            return None
        return ('literal', value, RDF + 'langString', language.lower())
    iri = expand(datatype) if datatype else XSD_STRING
    return ('literal', value, iri, None) if iri and iri != RDF + 'langString' else None


def matches_occurrence(db, pin, passage_id, expand):
    expected = {
        RDF + 'type': ('iri', RDF + 'Statement'),
        RDF + 'subject': pin.triple[0],
        RDF + 'predicate': pin.triple[1],
        RDF + 'object': pin.triple[2],
    }
    rows = db.execute(OCCURRENCE_ROWS, (pin.occurrence_id(),)).fetchall()
    if len(rows) != 4:
        return False
    for predicate, obj, kind, datatype, language, origin, run, start, end, passage in rows:
        if (origin, run, (start, end), passage) != ('asserted', None, pin.validity, passage_id):
            return False
        term = object_term(obj, kind, datatype, language, expand)
        if term is None or expected.pop(expand(predicate), None) != term:
            return False
    return not expected


def unique_stored_proposition(db, fact):
    # Match the reasoner's exact storage lookup. A second current record with
    # the same typed tuple cannot nominate either origin through an occurrence.
    from reasoning import stored_fact_id

    terms = tuple(fact[name] for name in ('subject', 'predicate', 'object', 'object_kind',
                                          'datatype', 'language'))
    try:
        return stored_fact_id(db, terms) == fact['fact_id']
    except ValueError:
        return False


def add_attestations(db, records, alias, pins=None):
    """Add the direct citations, the passages of the stored proof, its trace and the violations to each fact record.

    A fact with a trace gets derivation. origin and the validity dates still describe the stored assertion. A fact that uses
    a row with an error (reasoning.record_errors) gets information INCOMPLETE, and incomplete names each error.
    """
    if not records:
        return records
    from reasoning import ProofReader, error_fields

    proof = ProofReader(db)
    schema = dict(db.execute("SELECT name,type FROM sqlite_schema WHERE name IN "
                             "('kb_namespace','kb_entity','src_extraction_record')"))
    use_reviewed = pins is None
    scoped_pins = tuple(pin for pin in ((*REVIEWED_SOURCES, *RDF_DECLARATION_PINS) if use_reviewed else pins) if pin.alias == alias)
    ready = bool(scoped_pins) and all(schema.get(table) == 'table'
                         for table in ('kb_namespace', 'kb_entity', 'src_extraction_record'))
    expand = iris(db) if ready else None
    for fact in records:
        direct = fact['direct_attestations'] = []
        inferred = fact['inferred_support'] = []
        derivation = proof.derivation(fact['fact_id'])
        if derivation:
            fact['derivation'] = derivation
        fact.update(error_fields(proof.errors(fact['fact_id'])))
        conflicts = proof.conflicts(fact['fact_id'])
        if conflicts:
            fact.update(conflicts=conflicts, conflict_count=len(conflicts))
        if (derivation or fact['origin'] == 'derived') and proof.available:
            inferred.extend(dict(row) for row in db.execute(CITATION + """
                WHERE p.passage_id IN (SELECT value FROM json_each(?))
                ORDER BY p.passage_id
                """, (json.dumps(proof.support(fact['fact_id'])),)))
        if not expand:
            continue
        asserted = fact['origin'] == 'asserted' and fact['run_id'] is None
        derived = fact['origin'] == 'derived' and fact['run_id'] is not None
        if not (asserted or derived) or None in (fact['subject'], fact['predicate'], fact['object']):
            continue
        triple = (('iri', expand(fact['subject'])), ('iri', expand(fact['predicate'])),
                  object_term(fact['object'], fact['object_kind'], fact['datatype'], fact['language'], expand))
        validity = (fact['valid_from'], fact['valid_until'])
        skos_pins = reviewed_skos_pins(triple, alias) if use_reviewed else ()
        for pin in (*scoped_pins, *skos_pins):
            if (triple, validity) != (pin.triple, pin.validity):
                continue
            rows = pinned_citations(db, pin)
            if len(rows) != 1:
                continue
            citation = dict(rows[0])
            passage = citation['passage_id']
            if asserted and passage == fact['passage_id']:
                direct.append(dict(citation, sha256=pin.sha256, primary=True))
            elif matches_occurrence(db, pin, passage, expand):
                if derived and not unique_stored_proposition(db, fact):
                    continue
                citation.update(sha256=pin.sha256, primary=False)
                if pin.raw_sha256 is not None:
                    citation['raw_sha256'] = pin.raw_sha256
                if derived:
                    citation.update(evidence_role='direct-source-occurrence', occurrence_id=pin.occurrence_id())
                direct.append(citation)
    return records
