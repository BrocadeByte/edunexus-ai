package io.github.brocadebyte.edunexus.message.thirdparty.tencent;

import io.github.brocadebyte.edunexus.api.dto.sms.SmsInfoDTO;
import io.github.brocadebyte.edunexus.message.domain.po.MessageTemplate;
import io.github.brocadebyte.edunexus.message.thirdparty.ISmsHandler;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Service;

@Service("tencent")
@Slf4j
public class TencentSmsHandler implements ISmsHandler {
    @Override
    public void send(SmsInfoDTO platformSmsInfoDTO, MessageTemplate template) {
        //第三方发送短信验证码
        log.info("tencent平台，短信发送成功 ...");
        log.info("platformSmsInfoDTO：{}", platformSmsInfoDTO);
    }
}
