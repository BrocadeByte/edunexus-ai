package io.github.brocadebyte.edunexus.learning.service;

import io.github.brocadebyte.edunexus.learning.domain.vo.SignResultVO;

public interface ISignRecordService {
    SignResultVO addSignRecords();

    Byte[] querySignRecords();

}
