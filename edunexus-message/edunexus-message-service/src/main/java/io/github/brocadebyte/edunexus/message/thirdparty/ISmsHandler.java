package io.github.brocadebyte.edunexus.message.thirdparty;

import io.github.brocadebyte.edunexus.api.dto.sms.SmsInfoDTO;
import io.github.brocadebyte.edunexus.message.domain.po.MessageTemplate;

/**
 * 第三方接口对接平台
 */
public interface ISmsHandler {

    /**
     * 发送短信
     */
    void send(SmsInfoDTO platformSmsInfoDTO, MessageTemplate template);


}
