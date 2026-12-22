package io.github.brocadebyte.edunexus.message.thirdparty;

import io.github.brocadebyte.edunexus.api.dto.sms.SmsInfoDTO;
import io.github.brocadebyte.edunexus.message.domain.enums.SmsTemplate;
import io.github.brocadebyte.edunexus.message.service.ISmsService;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;

import java.util.HashMap;
import java.util.List;

@SpringBootTest
class ISmsHandlerTest {

    @Autowired
    private ISmsService smsService;

    @Test
    void send() {
        SmsInfoDTO dto = new SmsInfoDTO();
        dto.setPhones(List.of("13901517624", "15162153483"));
        dto.setTemplateCode(SmsTemplate.VERIFY_CODE.name());
        HashMap<String, String> params = new HashMap<>(1);
        params.put("code", "518518");
        dto.setTemplateParams(params);
        smsService.sendMessage(dto);
    }
}